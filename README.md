# What do memory-layer values store?

Do two people with different birthplaces rely on the same memory slots to recall
their cities? We studied this question in small GPT-style language models trained
on five subjects from the Pile and biographies of fictional people. One feed-forward
layer is replaced by a product-key memory (PKM). Each of four memory heads reads
32 slots from a shared table of 65,536 values.

[Phase 1 results](reports/final_metrics_report.md) · [Document loss](reports/doc_loss_full_run_report.md) · [Cross-person results and weights](https://huggingface.co/kalcy0n/memlayers-checkpoints/tree/450fbcc2c85b26f191d3094a8e585ab0260a37ac/replicated-pkm-v1) · [All reports](reports/README.md)

## What we found

**Memory helped recall.** In the six-layer experiment at 150M tokens, the three
learned-key runs averaged 42.3 held-out perplexity, compared with 45.0 for the
dense baseline at similar per-token compute. For people seen about 100 times,
accuracy on familiar sentence templates was 43.1% versus 12.7%. The frozen-key
run fell within the learned-key range for held-out loss. We ran the dense and
frozen-key controls once each. Learned-key seed 2 exceeded the training loss
spike threshold and is included in the mean.

**Important slots were shared across people.** In the eight-layer follow-up we
kept the same 360 facts about 80 people. For each target, we chose eight other
people with different answers to the same question. We ranked slots by total
retrieval weight across heads on two discovery wordings. We then tested two
other wordings of the target, switching off four slots at a time without
replacing them or rescaling the remaining weights.

| Whose four highest-weighted slots were switched off? | Mean accuracy drop at 500M tokens |
|---|---:|
| Target person, target attribute | 32.5 percentage points |
| Another person, same attribute | 30.6 percentage points |
| That same other person, different attribute | 2.8 percentage points |

We also measured the correct answer's log-score lead over the strongest wrong
answer. Switching off another person's slots for the same attribute reduced
that lead more than switching off their slots for a different attribute.
The extra drop grew from **0.650 nats at 150M tokens to 1.878 at 500M** on
average and increased in all three learned-key seeds.

The facts were selected for successful recall in the four seed-0 models.
Slot overlap and retrieval weights could differ between conditions. Only seed 0
passed both training checks. Seed 2 at 150M and seed 1 at 500M exceeded the
loss spike threshold. The results describe shared reliance on these prompts
and cannot establish where an individual fact is stored.

**Stronger document organization did not improve held-out loss.** In two
six-layer runs, an extra loss encouraged similar queries for halves of the same
document. The fraction of halves whose closest match by slot overlap was their
partner rose from 50.0% to 77.6%. Held-out loss went from 3.744 to 3.756 nats
per token. The baseline used CUDA mixed precision and the document runs used
MPS FP32, so small differences are hard to attribute to the loss alone.

## Reproduce the results

### Check the eight-layer analysis without a GPU

Download and extract [reproduction.zip](https://huggingface.co/kalcy0n/memlayers-checkpoints/resolve/450fbcc2c85b26f191d3094a8e585ab0260a37ac/replicated-pkm-v1/reproduction.zip).
From the extracted directory in a Python 3.12 environment, run

```bash
python -m pip install -r analysis/requirements.txt
python reproduce.py --tests
```

This checks the saved scores and regenerates the summary, tables and diagnostics
offline. To keep a copy of the report and figures, run
`python analysis/study.py --replayed --out rebuilt`. The archive's README also
covers inference with the [eight checkpoints](https://huggingface.co/kalcy0n/memlayers-checkpoints/tree/450fbcc2c85b26f191d3094a8e585ab0260a37ac/replicated-pkm-v1/checkpoints).
The [earlier matched-control analysis](https://huggingface.co/kalcy0n/memlayers-checkpoints/tree/450fbcc2c85b26f191d3094a8e585ab0260a37ac/results/150m-vs-500m)
uses a smaller subset and answers a different question.

### Run a six-layer experiment or evaluate a checkpoint

From this repository's root in a separate Python 3.12 environment, run

```bash
python -m pip install -r requirements.txt
python -m memlayers.run experiment=smoke seed=0 runtime=cpu
```

The smoke run uses the included sample. For full training, fetch the verified
[data-v1 release](https://huggingface.co/datasets/roieg/memlayers-data/tree/db21410b27824fd321b5e6ad4577d5e7fad65021)
once. To skip training, use a [Phase 1 checkpoint](https://huggingface.co/kalcy0n/memlayers-checkpoints/tree/450fbcc2c85b26f191d3094a8e585ab0260a37ac)
as the argument to `metrics.py`.

```bash
python -m data.fetch --version v1
python -m memlayers.run experiment=pkm seed=0
python metrics.py runs/pkm-s0/checkpoints/step_009156.pt
```

The [metrics viewer](metrics/README.md) saves JSON and HTML results.
Use `experiment=pkm_randkey` for frozen keys, `experiment=dense` for the
dense baseline or `experiment=pkm_doc` for the document loss.
[Phase 1 tables and figures](reports/final_metrics/) include the original
results for all five runs.

### Rebuild the 500M training stream

After fetching data-v1, choose a new output directory. The first command
streams additional text from a pinned Pile revision. The second checks an
existing build offline.

```bash
python -m data.build_scale_corpus --bundle data/v1 --output-dir runs/data-500m
python -m data.build_scale_corpus --bundle data/v1 --output-dir runs/data-500m --verify-only
```

The [builder](data/build_scale_corpus.py) preserves the first 150,475,264 tokens
byte for byte. It adds 69,903,053 tokens per subject, including separators,
with no new biographies or changes to the held-out sets. The two budgets
therefore differ in both background text and training duration.

The [original manifest](reports/scale_500m_manifest.json) records the source,
counts and checksums. The packed `train.bin` contains 499,990,529 little-endian
uint16 tokens. Of these, 499,990,528 are inputs for 30,517 batches of 32
sequences of length 512. The last token supplies the final next-token target.
The builder verifies the training file against the original SHA-256 before
publishing the directory. It leaves the six-layer training defaults unchanged.

### Development checks

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
python -m black --check .
```

[CI](.github/workflows/ci.yml) runs the tests, Black and a CPU training and
comparison smoke test. The full dataset checks require data-v1. See the
[validation report](reports/data6_template_fix_report.md) for details.

## Layout

```
metrics.py              checkpoint evaluation and local viewer
metrics/                individual metrics, controls and report generation
memlayers/              training and evaluation
  doc_loss.py           optional contrastive loss on pairs of document halves
  model.py              nanoGPT-style decoder; each layer's FFN is dense | pkm | peer
  memory.py             PKM and PEER behind one interface: read log, slot masking, key freezing
  readlog.py            read-log writer/reader + slot-usage statistics (fraction used, KL from uniform)
  data_fake.py          (a) uniform random tokens  (b) repeated-chunk copy task
  train.py              AdamW, grad accumulation, cosine+warmup, param groups, resume, CSV logging
  run.py                experiment + seed -> run dir; safe re-runs, resume, run lock (Hydra entry point)
  config.py             structured-config schema for conf/, and to_train_config()
  flops.py              forward FLOPs per token, whole model and per layer
  eval/                 evaluation: metric registry, EvalContext, fixed eval sets, schedule,
                        evals.csv / final_metrics.json writers, the training check, metrics/
  evaluate.py           post-hoc evaluation of any saved checkpoint
  runlog/               RunLogger: the run-dir files first, then optional sinks (W&B)
  wandb_sync.py         backfill W&B from finished run dirs (idempotent)
  compare.py            many run dirs -> runs/groups/curves/training_check/X2 tables + plots
  readlog_pass.py       which slots the fixed readlog_tokens read, per checkpoint (memmap ReadLog)
  devices.py            cuda > mps > cpu selection, sync, peak memory, RNG state
  configs/              8 flat YAML configs, superseded by conf/; kept for memlayers.train and bench/

conf/                   Hydra configs for memlayers.run: model/ data/ train/ eval/ logging/
                        runtime/ experiment/ (see reports/train1_run_layer_report.md)

bench/                  benchmarks and their results
  benchmark.py          probe (micro-batch) / speed / learn / summarize
  model_budget.py       parameter vs. per-token-MAC accounting
  mps_determinism.py    repeat- and resume-reproducibility, per device and FFN type
  make_report_tables.py regenerates the step-1 report tables from results/
  run_demo.sh           every benchmark in order
  colab_benchmark.ipynb the same benchmark on a Colab T4
  results/*.json        committed: the evidence behind the step-1 report

data/                   data-v1 and the 500M extension
  build_scale_corpus.py add five balanced Pile streams and verify the result
  common.py             config, cleaning, the 4096-token cap, fixed-constant hashing, gzip/JSONL IO
  pile_extract.py       streams the pinned Pile revision, archives raw JSONL per (split, subject)
  dedup.py              clean + cap + exact dedup + the 50% 13-gram contamination rule
  split.py              held-out label/test halves by seeded hash, trimmed to budget
  build.py              one entry point: --stage pile [--small]
  bios.py               bioS-style made-up people: facts, rewordings, fact prompts
  bios_data.py          name pools, value candidates, 20+4 templates per attribute
  bios_sample.py        a hand-reviewable markdown sample of generated biographies
  pack.py               selection, biography copies, interleave, packing, held-out bins
  loader.py             memmapped (B, 512) batches; seeded order; resumable
  manifest.py           the bundle manifest (every file's sha256) + committed copy
  fetch.py              download/verify the frozen bundle; offline verifier
  validate.py           A1-A18: every data check, on the real files
  q2_probe.py           fact-recall scorer -- a DATA CHECK, not the metric
  hand_samples.py       the committed hand-check pack under data/v1/samples/
  make_sample.py        packages the 1% build as data/v1_sample/
  report_tables.py      regenerates the data report's tables from the build's JSON
  v1_sample/            committed: the 1% build (7.9 MB) + a README per file
  v1/, v1_small/        local bundles. Fetch v1 with python -m data.fetch --version v1

data/manifests/v1.json  committed: the hash authority for the frozen bundle
configs/data/v1.yaml    every data target, the subject list, the seed, the pinned revision
docs/interfaces.md      dataset + biography file schemas (DRAFT, for the metrics owner)

step0_access/           one re-runnable script per step-0 access check
  check_01..13_*.py     environment, datasets, public models, our layers, faiss, MPS smoke test
  run_all.sh            runs them all (with a per-check watchdog)

logs/*.json             committed: the evidence behind the step-0 report
tests/                  unit and integration tests
reports/                study results and earlier checks, indexed in reports/README.md
```

## Environment details

The examples below use a Python 3.12 environment in `.venv` and a Unix shell.
If you have already installed the requirements, use your environment's `python`
in place of `.venv/bin/python`.

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

<details>
<summary>Second environment, needed only for the MoLE check (step 0, B1)</summary>

MoLE's modeling code targets `transformers==4.38.2` and breaks on 5.x
(`LlamaConfig` no longer exposes `rope_theta`). `step0_access/run_all.sh` routes that one
check to a second env automatically:

```bash
conda create -y -p .venv-mole python=3.12
.venv-mole/bin/pip install -r requirements-mole.txt
```
</details>

Some historical model access checks require Hugging Face authentication.

```bash
hf auth login
```

---

## Command reference

```bash
# Tests and small training runs
.venv/bin/python -m pytest

# a run: experiment + seed -> runs/<experiment>-s<seed>[-<tag>]/
.venv/bin/python -m memlayers.run experiment=smoke runtime=cpu   # sample run
.venv/bin/python -m memlayers.run experiment=pkm seed=0
.venv/bin/python -m memlayers.run experiment=pkm seed=0 train.steps=200 tag=pilot
.venv/bin/python -m memlayers.run -m experiment=pkm,pkm_randkey,dense,peer seed=0,1,2
# re-running the same command resumes a failed/killed run and refuses a done
# one (force=true moves it to <run_dir>.old-<n> and starts over)

# the fixed eval sets (once per machine; deterministic, checked at every run start)
.venv/bin/python -m memlayers.eval.eval_sets --version v1
# post-hoc evaluation of a saved checkpoint (final | init | <step> | all)
.venv/bin/python -m memlayers.evaluate run_dir=runs/pkm-s0 step=final
.venv/bin/python -m memlayers.evaluate run_dir=runs/pkm-s0 step=2000 metrics=[fact_recall]

# mirror a run to W&B (logging=wandb; logging.mode=offline without a login),
# and backfill runs done offline or with logging=files
.venv/bin/python -m memlayers.run experiment=pkm seed=0 logging=wandb
.venv/bin/python -m memlayers.wandb_sync runs/pkm-s0 runs/pkm-s1
# read logs for the analysis metrics (docs/metrics_interface.md)
.venv/bin/python -m memlayers.readlog_pass run_dir=runs/pkm-s0 step=[init,final]
# compare many runs: tables + plots under --out
.venv/bin/python -m memlayers.compare runs/ --out reports/compare/

# train one flat config (the older CLI; the bench scripts use it)
.venv/bin/python -m memlayers.train --config memlayers/configs/t1_pkm.yaml
.venv/bin/python -m memlayers.train --config memlayers/configs/t1_pkm.yaml \
    --set train.steps=50 train.micro_batch_size=8 runtime.out_dir=runs/scratch

# resume
.venv/bin/python -m memlayers.train --config memlayers/configs/t1_pkm.yaml \
    --resume runs/t1_pkm/ckpt.pt

# benchmarks (several hours; writes bench/results/*.json)
./bench/run_demo.sh                 # all phases
./bench/run_demo.sh probe speed     # selected phases
STEPS=50 LEARN_STEPS=100 ./bench/run_demo.sh    # quick smoke run

# parameter vs. FLOP budget for every config
.venv/bin/python bench/model_budget.py

# build the dataset (the Pile part): ~6 min, 1.27 GB download, 788 MB output
caffeinate -i .venv/bin/python -m data.build --config configs/data/v1.yaml --stage pile
.venv/bin/python -m data.build --config configs/data/v1.yaml --stage pile --small  # 1%, 7 s
.venv/bin/python -m data.make_sample --config configs/data/v1.yaml                 # the bundle
.venv/bin/python -m data.report_tables --config configs/data/v1.yaml               # report tables

# step-0 access checks
./step0_access/run_all.sh           # all; or `run_all.sh 05 06` for specific ones

# synthetic biographies: 2,500 people, 4 rewordings each, 100k fact prompts
caffeinate -i .venv/bin/python -m data.bios --config configs/data/v1.yaml
.venv/bin/python -m data.bios_sample --config configs/data/v1.yaml --n 20

# pack into token files, hash the bundle, verify it
.venv/bin/python -m data.pack --config configs/data/v1.yaml        # 16 s
.venv/bin/python -m data.manifest --config configs/data/v1.yaml
.venv/bin/python -m data.fetch --version v1 --verify-only          # offline check
.venv/bin/python bench/check_pack_invariants.py                    # on the real build

# train on the real data (data.source=real verifies the bundle before step 0)
.venv/bin/python bench/smoke_real_data.py --config memlayers/configs/t1_pkm.yaml \
    --steps 300 --micro-batch-size 32

# validate the whole build, and make the hand-check pack
caffeinate -i .venv/bin/python -m data.validate --config configs/data/v1.yaml
.venv/bin/python -m data.hand_samples --config configs/data/v1.yaml

# are the biography facts learnable? ~2h20 (trains for 2h, evaluates 7 times)
caffeinate -i .venv/bin/python bench/learnability_run.py --steps 5830 --eval-every 972
```

## Training and evaluation

An experiment and seed identify a run in `runs/<experiment>-s<seed>[-<tag>]/`.
Re-running a command resumes an interrupted run from `checkpoints/last.pt`
and refuses to overwrite a finished one. See the [run lifecycle](reports/train1_run_layer_report.md).

The five original Phase 1 runs used CUDA. To run the same configurations
sequentially on a CUDA machine, first fetch data-v1 as described above.

```bash
.venv/bin/python -m memlayers.run -m experiment=pkm seed=0,1,2 runtime=cuda
.venv/bin/python -m memlayers.run experiment=pkm_randkey seed=0 runtime=cuda
.venv/bin/python -m memlayers.run experiment=dense seed=0 runtime=cuda
```

The two document-loss runs used `experiment=pkm_doc`, `runtime=mac` and seeds
0 and 1. Add `logging=wandb` for optional W&B logging.

For a controlled comparison use the same device and precision for each run.
`memlayers.compare` warns when these differ and flags runs that changed
devices on resume.

**After the runs**

```bash
# read logs for the 4 memory runs (2.95 GB per checkpoint; the analysis metrics read them)
for r in pkm-s0 pkm-s1 pkm-s2 pkm_randkey-s0; do
  .venv/bin/python -m memlayers.readlog_pass run_dir=runs/$r step=[init,final]
done
# post-hoc evaluation of any checkpoint (final | init | <step> | all), e.g. a new metric
.venv/bin/python -m memlayers.evaluate run_dir=runs/pkm-s0 step=final metrics=[fact_recall]
# all runs -> tables (runs, groups, curves, training checks, X2) and plots
.venv/bin/python -m memlayers.compare runs/ --out reports/compare/
# W&B backfill for runs logged offline or with logging=files (idempotent)
.venv/bin/python -m memlayers.wandb_sync runs/pkm-s0 runs/pkm-s1
```

**A run dir:**

```
runs/pkm-s0/
  config.yaml  overrides.yaml  meta.json  status.json  stdout.log
  train_log.csv  evals.csv  eval_timing.csv  final_metrics.json  training_check.json
  checkpoints/step_<6d>.pt  (weights, fp32, one per eval point)   checkpoints/last.pt (resumable)
  readlogs/step_<6d>/       (after memlayers.readlog_pass)        analysis/<metric>/ (metric artifacts)
```

**Colab or another GPU.** `notebooks/colab_run.ipynb` mounts Drive, clones a
pinned commit, installs the pinned CUDA build, and fetches the data to Drive
(`python -m data.fetch --version v1 --data-root /content/drive/MyDrive/memlayers/data`).
It then runs `python -m memlayers.run experiment=... seed=... runtime=colab`.

On any CUDA machine, `runtime=cuda` picks bf16 autocast on compute capability
8.0+ (A100, L4, H100) and fp16 with a GradScaler below (T4, V100). The memory
layer always runs in fp32.

**Writing an analysis metric:** see `docs/metrics_interface.md` and the test
kit `memlayers.eval.testkit`.

## Using the code

### A model with a memory layer

```python
from memlayers.model import GPT, GPTConfig

cfg = GPTConfig(
    n_layer=6, n_head=6, n_embd=384, block_size=512, vocab_size=50257,
    memory_layers=(3,), memory_kind="pkm",
    memory=dict(num_keys=256, topk=32, heads=4, dim_head=128, query_batchnorm=True),
)
model = GPT(cfg)
model.param_counts()   # {'embedding': ..., 'backbone': ..., 'memory_values': ..., ...}
```

`memory_kind="peer"` swaps in PEER; `ffn_types=["dense","dense","pkm",...]` sets the FFN of
every layer individually.

### Reading the read log

```python
model.set_read_logging(True)
logits, loss = model(idx, targets)
for layer, read in model.read_logs().items():
    read.indices   # int64 [batch, seq, heads, topk] -- which slots each token read
    read.weights   # float  [batch, seq, heads, topk] -- the gate weight each slot got
```

Both layers expose the same shapes. Read-out is done with forward hooks rather than by
patching the installed packages; a test rebuilds each layer's output from the logged indices
and weights alone and gets a bit-exact match, so the log is provably what the layer used.

### Switching slots off

```python
model.set_mask_slots({3: [17, 290, 4001]}, renormalize=False)
```

Masking happens **after** the top-k search: the search is untouched and the next-best slot
does *not* take a masked slot's place. Renormalizing the surviving weights is a flag, off by
default, so both variants can be reported.

### The random-key twin

```python
memory=dict(..., freeze_keys=True)    # keys stay at their random init, values still train
```

---

## Gotchas worth knowing before you touch this code

These are the findings that cost real time; both reports have the detail.

1. **`product-key-memory`'s query-BatchNorm path is broken** in 0.3.0 — the path Lample et al.
   2019 actually describe. `MaskedBatchNorm1D` hands a 3-D `[(b·p·h), t, d]` tensor to
   `nn.BatchNorm1d(dim_head)`, which treats the sequence dim as channels and raises.
   `memory.QueryBatchNorm` replaces it. This is our code, not the package's.
2. **`PEER-pytorch` defaults `non_competing_scores=True`**, which collapses the per-head
   top-k to **1** expert — 32× sparser than intended. Every PEER config here sets it to
   `False` explicitly, and the wrapper warns if you don't.
3. **MPS is not reproducible, and the non-determinism is specific to the memory layers.**
   Dense diverges ≤1e-6 in loss over 40 steps; PKM/PEER diverge 1e-4 to 1e-2. The cause is
   the scatter-add in the memory gather's backward, which uses atomics on *any* GPU backend —
   CUDA included, so a GPU will not fix it. The resume test therefore runs on CPU, where it is
   exact. Don't attribute a small loss difference between two memory runs to an intervention
   without a measured noise floor or multiple seeds.
4. **Parameter count does not set the time budget.** A memory layer is ~2% of forward FLOPs
   while holding 41–73% of the parameters, and the tied output projection is 62% of a T1
   model's compute. Size runs from measured tokens/sec (`bench/model_budget.py` prints both).
5. **PEER needs far more activation memory than PKM** — it materializes two `[b,n,h,k,d]`
   gathers (6.4 GB fp32 at T1 benchmark shapes) where PKM's fused `EmbeddingBag` materializes
   none. Watch this when sizing PEER on a 16 GB GPU.
6. **Read logging is free in time (1.00–1.02×) but not in space** — 0.512 GB per million
   tokens. A full 150M-token run would write ~77 GB, so log a slice (`read_log_steps`) or use
   the always-on `track_slot_usage` histogram instead.
7. **`zstandard` is required** to stream the Pile's `.jsonl.zst` shards; `datasets` does not
   pull it in. It's pinned in `requirements.txt`.
8. **SlimPajama is gone from the Hub** — both `MBZUAI-LLM/SlimPajama-627B-DC` and its
   `cerebras` upstream 404 even authenticated. The step-0 check falls back to
   `venketh/SlimPajama-62B`.

---

## Credits

Built on [nanoGPT](https://github.com/karpathy/nanoGPT) (model structure),
[product-key-memory](https://github.com/lucidrains/product-key-memory) and
[PEER-pytorch](https://github.com/lucidrains/PEER-pytorch) (the memory layers).

Papers the design follows: Lample et al., [*Large Memory Layers with Product
Keys*](https://arxiv.org/abs/1907.05242) (2019); He, [*Mixture of A Million
Experts*](https://arxiv.org/abs/2407.04153) (2024); Allen-Zhu & Li, [*Physics of Language
Models 3.1*](https://arxiv.org/abs/2309.14316) (2023) for the bioS synthetic-biography
design; Berges et al., [*Memory Layers at
Scale*](https://arxiv.org/abs/2412.09764) (2024).
