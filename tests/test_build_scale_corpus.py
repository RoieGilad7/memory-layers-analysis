"""Offline checks for the 500M follow-up corpus builder."""

from contextlib import nullcontext
from hashlib import sha256
from io import StringIO
import json
from types import SimpleNamespace

import numpy as np
import pytest

from data import build_scale_corpus as scale
from data.common import read_jsonl


def test_overlap_counts_occurrences_and_rejects_whole_document():
    docs = [
        np.array([1, 1, 2, 3], dtype=np.uint64),
        np.array([2, 4, 5, 6], dtype=np.uint64),
    ]
    overlap = scale.HeldoutOverlap(docs, np.array([4], dtype=np.uint64), 0.5)
    assert overlap.admit(np.array([1, 1], dtype=np.uint64))
    assert overlap.maximum_fraction() == 0.5
    assert overlap.admit(np.array([1], dtype=np.uint64))
    assert not overlap.admit(np.array([2, 5], dtype=np.uint64))
    # The rejected document must not consume the second document's budget.
    assert overlap.admit(np.array([5], dtype=np.uint64))
    assert not overlap.admit(np.array([6], dtype=np.uint64))
    with pytest.raises(ValueError, match="overlap limit"):
        scale.HeldoutOverlap(docs, np.array([1, 2], dtype=np.uint64), 0.5)


@pytest.fixture
def small_build(tmp_path, monkeypatch):
    """One v1 block, five tiny subject quotas and an in-memory Pile shard."""
    bundle, output = tmp_path / "bundle", tmp_path / "output"
    cfg = scale._config(bundle)
    cfg.tokens_dir.mkdir(parents=True)
    prefix = np.arange(cfg.block_size, dtype="<u2").tobytes()
    (cfg.tokens_dir / "train.bin").write_bytes(prefix)
    cfg.manifest_dir = tmp_path
    entry = {
        "path": "tokens/train.bin",
        "bytes": len(prefix),
        "sha256": sha256(prefix).hexdigest(),
    }
    (tmp_path / "v1.json").write_text(json.dumps({"files": [entry]}), encoding="utf-8")
    monkeypatch.setattr(scale, "_config", lambda path: cfg)
    encoder = SimpleNamespace(encode_ordinary=lambda text: list(text.encode("ascii")))
    monkeypatch.setattr(scale, "get_encoder", lambda *args: encoder)

    def references(cfg):
        budgets = {
            subject: scale.HeldoutOverlap(
                [np.arange(4, dtype=np.uint64)], np.array([], dtype=np.uint64), 0.5
            )
            for subject in cfg.train_subjects
        }
        return {sha256(b"x" * 80).hexdigest()}, budgets, {"Regina Falk"}

    monkeypatch.setattr(scale, "reference_sets", references)
    first = cfg.train_subjects[0]
    records = [(first, "tiny"), (first, "Regina Falk " + "z" * 80), (first, "x" * 80)]
    records.extend(
        (subject, letter * 72)
        for subject, letter in zip(cfg.train_subjects, "abcde", strict=True)
    )
    stream = "".join(
        json.dumps({"meta": {"pile_set_name": s}, "text": t}) + "\n" for s, t in records
    )
    monkeypatch.setattr(
        scale, "_source", lambda *args: (nullcontext(), None, StringIO(stream))
    )
    expected = prefix + b"".join(
        np.array([cfg.eot_token] + [ord(letter)] * 64, dtype="<u2").tobytes()
        for letter in "abcde"
    )
    monkeypatch.setattr(scale, "TOTAL_TOKENS", len(expected) // 2)
    monkeypatch.setattr(scale, "TRAIN_SHA256", sha256(expected).hexdigest())
    return bundle, output, expected


def test_build_preserves_prefix_and_balances_subjects(small_build, monkeypatch):
    bundle, output, expected = small_build
    args = ["--bundle", str(bundle), "--output-dir", str(output)]
    scale.main(args)
    assert (output / "train.bin").read_bytes() == expected
    rows = list(read_jsonl(output / "source-docs.jsonl.gz"))
    assert [row["packed_tokens"] for row in rows] == [64] * 5
    assert [row["line"] for row in rows] == [4, 5, 6, 7, 8]
    manifest = json.loads((output / "build-manifest.json").read_text())
    counts = manifest["new_subjects"]["Pile-CC"]
    assert (
        counts["under_min_tokens"]
        == counts["exact_duplicates"]
        == counts["biography_name"]
        == 1
    )
    monkeypatch.setattr(
        scale, "_source", lambda *args: pytest.fail("Unexpected network request")
    )
    scale.main([*args, "--verify-only"])
    with pytest.raises(FileExistsError):
        scale.main(args)
    assert (output / "train.bin").read_bytes() == expected


@pytest.mark.parametrize(
    "name", ["train.bin", "source-docs.jsonl.gz", "SHA256SUMS", "build-manifest.json"]
)
def test_verify_rejects_corrupt_archive(small_build, name):
    bundle, output, _ = small_build
    scale.build(bundle, output)
    path = output / name
    if name == "build-manifest.json":
        manifest = json.loads(path.read_text())
        manifest["v1_bundle_sha256"] = "0" * 64
        path.write_text(json.dumps(manifest))
    else:
        raw = path.read_bytes()
        path.write_bytes(bytes([raw[0] ^ 1]) + raw[1:])
    with pytest.raises(ValueError):
        scale.build(bundle, output, verify_only=True)


def test_failed_checksum_does_not_publish_build(small_build, monkeypatch):
    bundle, output, _ = small_build
    base = bundle / "tokens/train.bin"
    original = base.read_bytes()
    monkeypatch.setattr(scale, "TRAIN_SHA256", "0" * 64)
    with pytest.raises(ValueError, match="500M SHA-256"):
        scale.build(bundle, output)
    assert not output.exists()
    assert base.read_bytes() == original


def test_bad_prefix_aborts_before_streaming(small_build, monkeypatch):
    bundle, output, _ = small_build
    (bundle / "tokens/train.bin").write_bytes(b"wrong prefix")
    monkeypatch.setattr(
        scale, "_source", lambda *args: pytest.fail("Unexpected network request")
    )
    with pytest.raises(RuntimeError, match="failed verification"):
        scale.build(bundle, output)
    assert not output.exists()
