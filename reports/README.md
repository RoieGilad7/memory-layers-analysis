# Reports

## Study results

| Question | Evidence |
|---|---|
| How did six-layer PKM compare with frozen keys and the dense model? | [Phase 1 report](final_metrics_report.md), [tables and figures](final_metrics/), [PDF](final_metrics_analysis.pdf) |
| Did an extra loss organize slots by document and improve recall? | [Two-seed comparison](doc_loss_full_run_report.md), [slot overlap](doc_loss_full_run_slots.json), [metrics](doc_loss_full_run_compare.json) |
| Could repeated facts supply a training signal? | [Feasibility checks](fact_loss_checks_report.md). No fact-level loss was trained. |
| Did different people rely on the same slots at 150M and 500M tokens? | [Eight-layer results, scores, reproduction archive and weights](https://huggingface.co/kalcy0n/memlayers-checkpoints/tree/450fbcc2c85b26f191d3094a8e585ab0260a37ac/replicated-pkm-v1) |
| How was the 500M training corpus built? | [Build manifest](scale_500m_manifest.json), [builder](../data/build_scale_corpus.py), [instructions](../README.md#rebuild-the-500m-training-stream) |

## Dataset development and training infrastructure

For the released dataset, use the [final data-v1 report](data6_template_fix_report.md).
The earlier data reports describe intermediate builds with different counts.

| report | step | status |
|---|---|---|
| [`step0_access_report.md`](step0_access_report.md) | **0** — every dataset, model, package and tool reachable and runnable on an Apple-Silicon Mac | **current** for step 0 |
| [`step1_demo_report.md`](step1_demo_report.md) | **1** — the training code proven end to end on fake data, with speed and memory measured to size the real runs | **current** for step 1, with one exception: its biography-generator sections (C5, and the file list) describe `tools/bio_generator.py`, which data step 2 replaced with the config-driven `data/bios.py` |
| [`data1_pile_report.md`](data1_pile_report.md) | **2a** — the Pile half of dataset v1: streaming a pinned revision, cleaning, dedup and the held-out split | **historical** — superseded by data step 5 |
| [`data2_bios_report.md`](data2_bios_report.md) | **2b** — the made-up biographies: people, facts, rewordings and fact prompts | **historical** — superseded by data step 5, which rebuilt the biographies to close the answer leak and rewrote all 120 templates |
| [`data3_pack_report.md`](data3_pack_report.md) | **2c** — packing into token files, the bundle manifest, `fetch`, and the loader | **historical** — superseded by data step 5; the token counts and every hash moved in the rebuild |
| [`data4_validation_report.md`](data4_validation_report.md) | **2d** — every data check (A1–A18) on the full build, the hand-check pack, and the learnability run | **historical** — superseded by data step 5. A13 fails here and is fixed there; its §6 record of three bugs validation found in the validator still stands |
| [`data5_fix_report.md`](data5_fix_report.md) | **2e** — the answer-leak fix, the first template rewrite, re-validation, the three A18 runs, the cleanup and review pass | **historical for the final figures** — superseded by data step 6; its answer-leak fix (§2) and cleanup (§8) still stand |
| [`data6_template_fix_report.md`](data6_template_fix_report.md) | **2f** — every template now states the fact it carries, the `{obj}`/`{subj}` grammar fix, the rebuild, A1–A18 and the freeze figures | **current — the source of truth for data v1** |
| [`train1_run_layer_report.md`](train1_run_layer_report.md) | **T1** — training prompt 1: Hydra configs under `conf/`, `python -m memlayers.run`, the run dir lifecycle, safe re-runs and resume, FLOPs per token | **current** for the run layer (prompts 2–5 extend it) |
| [`train2_evaluation_report.md`](train2_evaluation_report.md) | **T2** — training prompt 2: `memlayers/eval/` (registry, three built-in metrics, fixed eval sets, schedule, training check), `memlayers.evaluate`, the A18 regression | **current** for evaluation |
| [`train3_logging_compare_report.md`](train3_logging_compare_report.md) | **T3** — training prompt 3: `memlayers/runlog/` (one run logger, optional W&B mirror), `memlayers.wandb_sync`, `memlayers.compare` (tables, plots, X2, the dense rule); smoke runs on the committed 1% sample | **current** for logging and compare |
| [`train4_readlogs_report.md`](train4_readlogs_report.md) | **T4** — training prompt 4: the read-log pass and `ReadLog` reader, `readlog_tokens`, EvalContext helpers for the analysis metrics, `docs/metrics_interface.md`, the metric test kit | **current** for read logs and the metric interface |
| [`train5_gpu_pilot_report.md`](train5_gpu_pilot_report.md) | **T5** — training prompt 5: CUDA/Colab runtimes and precision rules, the CI smoke job, the 1,500-step real-data pilot, the chosen thresholds, and the Phase 1 commands | **current** for the pilot and launch commands |
