"""Rebuild the 500M follow-up stream from the verified data-v1 release.

    python -m data.fetch --version v1
    python -m data.build_scale_corpus --bundle data/v1 --output-dir runs/data-500m

Append --verify-only to the second command to check an existing build offline.
This script preserves the entire packed prefix and all biography offsets. It
streams only the additional background text from the pinned Pile revision.
"""

import argparse
from collections import Counter
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import numpy as np
import requests
from urllib3.exceptions import HTTPError
import yaml
import zstandard

from data.bios import _CAP_WORD
from data.common import (
    ROOT,
    DataConfig,
    get_encoder,
    ngram_hashes,
    open_write,
    read_jsonl,
    write_jsonl,
)
from data.dedup import _train_ngram_index, clean_record
from data.fetch import require_verified
from data.manifest import sha256_file
from data.pack import read_index

TOKEN_DTYPE = np.dtype("<u2")
# The last token provides the next-token target of the final full batch.
BATCH_TOKENS = 512 * 32
TOTAL_TOKENS = (500_000_000 // BATCH_TOKENS) * BATCH_TOKENS + 1
# Recorded by the 500M training runs, independent of the local manifest.
TRAIN_SHA256 = "1b9356754894120e39fb982b01f7a3a5e58fdfafcc2fb1f846c10173398363e6"


def matching_positions(haystack, needles):
    positions = np.searchsorted(haystack, needles)
    valid = positions < len(haystack)
    matches = np.zeros(len(needles), dtype=bool)
    matches[valid] = haystack[positions[valid]] == needles[valid]
    return positions, matches


class HeldoutOverlap:
    """Preserve v1's per-document overlap limit while adding same-subject text."""

    def __init__(self, documents, original_train, limit):
        lengths = np.array([len(grams) for grams in documents], dtype=np.int64)
        grams = np.concatenate(documents)
        order = np.argsort(grams)
        occurrences = grams[order]
        self.docs = np.repeat(np.arange(len(lengths)), lengths)[order]
        self.keys, self.starts = np.unique(occurrences, return_index=True)
        self.ends = np.r_[self.starts[1:], len(occurrences)]
        _, hits = matching_positions(original_train, occurrences)
        _, self.seen = matching_positions(original_train, self.keys)
        self.counts = np.bincount(self.docs[hits], minlength=len(lengths))
        self.lengths = lengths
        self.budget = np.floor(lengths * limit).astype(np.int64)
        if np.any(self.counts > self.budget):
            raise ValueError(
                "The frozen held-out document exceeds its published overlap limit"
            )

    def admit(self, grams):
        positions, matches = matching_positions(self.keys, np.unique(grams))
        matched = positions[matches]
        new = matched[~self.seen[matched]]
        if not new.size:
            return True
        added = np.bincount(
            np.concatenate([self.docs[self.starts[i] : self.ends[i]] for i in new]),
            minlength=self.lengths.size,
        )
        if np.any(self.counts + added > self.budget):
            return False
        self.seen[new] = True
        self.counts += added
        return True

    def maximum_fraction(self):
        nonempty = self.lengths > 0
        return float((self.counts[nonempty] / self.lengths[nonempty]).max(initial=0.0))


def reference_sets(cfg):
    """Hash exact duplicates and index the frozen held-out overlap budgets."""
    paths = [cfg.train_dir / f"{cfg.slug(s)}.jsonl.gz" for s in cfg.train_subjects]
    keys = {s: [] for s in cfg.train_subjects}
    for half in cfg.heldout_halves:
        paths.extend(
            cfg.heldout_dir / half / f"{cfg.slug(s)}.jsonl.gz" for s in cfg.all_subjects
        )
        index = read_index(cfg.heldout_dir / f"{half}.idx.parquet")
        tokens = np.memmap(cfg.heldout_dir / f"{half}.bin", mode="r", dtype=TOKEN_DTYPE)
        for subject, start, length in zip(
            index["subject"], index["start"], index["length"], strict=True
        ):
            if subject in keys:
                keys[subject].append(
                    ngram_hashes(tokens[start : start + length], cfg.ngram_n)
                )
    seen = {row["sha256"] for path in paths for row in read_jsonl(path)}
    names = {row["name"] for row in read_jsonl(cfg.bios_dir / "people.jsonl")}
    encoder = get_encoder(cfg.tokenizer_name, cfg.vocab_size)
    budgets = {}
    for subject, documents in keys.items():
        original = _train_ngram_index(cfg, encoder, subject)
        budgets[subject] = HeldoutOverlap(documents, original, cfg.ngram_drop_threshold)
        print(f"{subject}: initialized the v1 overlap budget", flush=True)
    return seen, budgets, names


def contains_bio_name(text, names):
    previous = None
    for match in _CAP_WORD.finditer(text):
        if (
            previous
            and match.start() == previous.end() + 1
            and text[previous.end()] == " "
        ):
            if text[previous.start() : match.end()] in names:
                return True
        previous = match
    return False


def _source(cfg, filename):
    # Verification needs neither a tokenizer cache nor a Hub connection.
    from data.pile_extract import _open_stream

    return _open_stream(cfg, filename)


def append_text(cfg, output, index, subjects, seen, heldout, names):
    encoder = get_encoder(cfg.tokenizer_name, cfg.vocab_size)
    remaining = dict(subjects)
    total = sum(remaining.values())
    counts = {subject: Counter() for subject in remaining}
    eot = np.array([cfg.eot_token], dtype=TOKEN_DTYPE).tobytes()
    scanned = {}
    for filename in cfg.train_fallback_files:
        last_line = 0
        for attempt in range(3):
            try:
                response, _, stream = _source(cfg, filename)
                with response, stream:
                    for line, raw in enumerate(stream, 1):
                        if line <= last_line:
                            continue
                        document = json.loads(raw)
                        subject = document.get("meta", {}).get("pile_set_name")
                        if remaining.get(subject, 0):
                            record, reason = clean_record(
                                encoder,
                                {
                                    "doc_id": cfg.doc_id(subject, filename, line),
                                    "source": filename,
                                    "line": line,
                                    "subject": subject,
                                    "split": "train",
                                    "text": document["text"],
                                },
                                cfg,
                            )
                            n = append_document(
                                cfg,
                                encoder,
                                output,
                                index,
                                eot,
                                record,
                                reason,
                                remaining[subject],
                                counts[subject],
                                seen,
                                heldout[subject],
                                names,
                            )
                            remaining[subject] -= n
                            total -= n
                        last_line = line
                        if line % 50_000 == 0:
                            print(
                                filename,
                                f"line {line:,}",
                                "remaining",
                                remaining,
                                flush=True,
                            )
                        if total == 0:
                            break
                break
            except (requests.RequestException, HTTPError, zstandard.ZstdError) as exc:
                if attempt == 2:
                    raise
                print(
                    f"Retrying {filename} from line {last_line:,}: {type(exc).__name__}",
                    flush=True,
                )
        scanned[filename] = last_line
        if total == 0:
            return counts, scanned
    raise RuntimeError(f"Source shards ran short: {remaining}")


def append_document(
    cfg,
    encoder,
    output,
    index,
    eot,
    record,
    reason,
    remaining,
    counts,
    seen,
    heldout,
    names,
):
    if record is None:
        counts[reason] += 1
        return 0
    digest, text = record["sha256"], record["text"]
    if digest in seen:
        counts["exact_duplicates"] += 1
        return 0
    if contains_bio_name(text, names):
        counts["biography_name"] += 1
        return 0
    tokens = encoder.encode_ordinary(text)[: remaining - 1]
    if not heldout.admit(ngram_hashes(tokens, cfg.ngram_n)):
        counts["heldout_overlap"] += 1
        return 0
    output.write(eot)
    output.write(np.asarray(tokens, dtype=TOKEN_DTYPE).tobytes())
    seen.add(digest)
    write_jsonl(
        index,
        {
            "doc_id": record["doc_id"],
            "source": record["source"],
            "line": record["line"],
            "subject": record["subject"],
            "sha256_cleaned_document": digest,
            "packed_tokens": len(tokens),
        },
    )
    consumed = 1 + len(tokens)
    counts.update(documents=1, text_tokens=len(tokens), separator_tokens=1)
    tail = remaining - consumed
    if 0 < tail <= cfg.min_tokens:
        output.write(eot * tail)
        counts["padding_tokens"] += tail
        consumed += tail
    return consumed


def _config(bundle):
    raw = yaml.safe_load((ROOT / "configs/data/v1.yaml").read_text(encoding="utf-8"))
    # Only the data directory moves. Keep the verification manifest in git.
    original = raw["paths"]["root"]
    raw["paths"] = {
        key: str(bundle / Path(value).relative_to(original))
        for key, value in raw["paths"].items()
    }
    return DataConfig(raw=raw)


def _provenance(cfg):
    verified = require_verified(cfg, "v1")
    base = cfg.tokens_dir / "train.bin"
    tokens, extra = divmod(base.stat().st_size, TOKEN_DTYPE.itemsize)
    if extra or tokens % cfg.block_size or not 0 < tokens < TOTAL_TOKENS:
        raise ValueError("Expected an aligned v1 prefix smaller than the 500M budget")
    return {
        "tokens": TOTAL_TOKENS,
        "tokens_consumed": TOTAL_TOKENS - 1,
        "block_size": cfg.block_size,
        "tokenizer": cfg.tokenizer_name,
        "dtype": TOKEN_DTYPE.str,
        "v1_prefix_tokens": tokens,
        "v1_train_sha256": sha256_file(base),
        "v1_bundle_sha256": verified["data_sha256"],
        "train_bin_sha256": TRAIN_SHA256,
        "source_dataset": cfg.dataset,
        "source_revision": cfg.revision,
        "heldout_ngram_size": cfg.ngram_n,
        "heldout_overlap_limit": cfg.ngram_drop_threshold,
    }


def _verify(directory, provenance):
    manifest = json.loads(
        (directory / "build-manifest.json").read_text(encoding="utf-8")
    )
    for key, value in provenance.items():
        if manifest.get(key) != value:
            raise ValueError(f"Unexpected {key} in build-manifest.json")
    train = directory / "train.bin"
    if train.stat().st_size != TOTAL_TOKENS * TOKEN_DTYPE.itemsize:
        raise ValueError("Unexpected size for train.bin")
    if sha256_file(train) != TRAIN_SHA256:
        raise ValueError("train.bin differs from the published 500M SHA-256")
    if sha256_file(directory / "source-docs.jsonl.gz") != manifest.get(
        "source_docs_sha256"
    ):
        raise ValueError("source-docs.jsonl.gz does not match the build manifest")
    checksums = (directory / "SHA256SUMS").read_text(encoding="ascii").splitlines()
    if f"{TRAIN_SHA256}  train.bin" not in checksums:
        raise ValueError("SHA256SUMS does not contain the published train.bin checksum")


def _pack(cfg, directory, provenance):
    subjects = cfg.train_subjects
    budget, remainder = divmod(
        TOTAL_TOKENS - provenance["v1_prefix_tokens"], len(subjects)
    )
    targets = {subject: budget + (i < remainder) for i, subject in enumerate(subjects)}
    index = directory / "source-docs.jsonl.gz"
    seen, heldout, names = reference_sets(cfg)
    with (
        (directory / "train.bin").open("xb") as stream,
        (cfg.tokens_dir / "train.bin").open("rb") as frozen,
        open_write(index) as rows,
    ):
        shutil.copyfileobj(frozen, stream, 4 * 1024 * 1024)
        counts, scanned = append_text(cfg, stream, rows, targets, seen, heldout, names)
    manifest = {
        **provenance,
        "source_docs_sha256": sha256_file(index),
        "source_lines": scanned,
        "new_subjects": counts,
        "heldout_overlap_maximum_by_subject": {
            subject: overlap.maximum_fraction() for subject, overlap in heldout.items()
        },
        "heldout_policy": "Preserve the published v1 same-subject 13-gram limit for every held-out document.",
    }
    (directory / "build-manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    (directory / "SHA256SUMS").write_text(
        f"{TRAIN_SHA256}  train.bin\n", encoding="ascii", newline="\n"
    )


def build(bundle, destination, *, verify_only=False):
    if not verify_only and destination.exists():
        raise FileExistsError(
            f"Use a new output directory or --verify-only: {destination}"
        )
    cfg = _config(bundle)
    provenance = _provenance(cfg)
    if verify_only:
        _verify(destination, provenance)
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)
        # Publish a complete verified directory, never an interrupted stream.
        with TemporaryDirectory(dir=destination.parent) as tmp:
            stage = Path(tmp) / "corpus"
            stage.mkdir()
            _pack(cfg, stage, provenance)
            _verify(stage, provenance)
            stage.rename(destination)
    print(f"Verified {TOTAL_TOKENS:,} packed tokens with SHA-256 {TRAIN_SHA256}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, default=ROOT / "data/v1")
    parser.add_argument(
        "--output-dir",
        type=Path,
        required=True,
        help="New directory for the build, or an existing one to verify",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Check the existing output without streaming data",
    )
    args = parser.parse_args(argv)
    build(
        args.bundle.resolve(), args.output_dir.resolve(), verify_only=args.verify_only
    )


if __name__ == "__main__":
    main()
