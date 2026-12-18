# Browser Agent Lab

A browser-agent lab for turning a user goal into a verified browser outcome. It covers a raw HTML baseline, browser execution and evidence capture, and short page representations with guarded actions.

| Chapter | What it tests |
|---|---|
| 0 | A raw HTML baseline across eight public demo tasks (`30/40` passed) |
| 1 | Browser behavior, expected failures, action evidence, and JSONL telemetry |
| 2 | Indexed page context (`48,791 -> 78` tokens), action authorization, and changing pages |
| 3 | Agent loop (`Look -> Choose -> Guard -> Act -> Verify`), payment reconciliation, and 5-case regression suite |
| 4 | Failure audit, stall detection, top-layer numbered vision, memory compaction, and modal recovery |
| 5 | Crash-safe effect ledgers, turn checkpoints, OTel GenAI spans, Step-N replay, Trace Viewer, and CDP human takeover |
| 6 | 20-task `pass@1`/`pass^k` eval harness, prefix-stable prompt caching, tiered model routing, deterministic fast-path self-healing, and the 3-way Bitter Lesson benchmark |

## Run the lab

Run commands from the repository root with Python 3.11 or later.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m playwright install chromium
mkdir -p outputs
```

For the isolated Docker checks, use Docker with Compose. Use `docker-compose` if your installation provides the standalone executable.

```sh
RUNNER_UID="$(id -u)" RUNNER_GID="$(id -g)" docker compose run --build --rm runner
RUNNER_UID="$(id -u)" RUNNER_GID="$(id -g)" docker compose run --rm runner python -m chapter1.testbed
RUNNER_UID="$(id -u)" RUNNER_GID="$(id -g)" docker compose run --rm runner python -m chapter2.stress_lab
```

The public-site token benchmark runs from the host and needs internet access. It makes no model calls.

```sh
TRACE_PATH=outputs/chapter1.jsonl .venv/bin/python -m chapter2.check_indexer
.venv/bin/python -m chapter2.benchmark
```

For the local authorization check, run `.venv/bin/python -m chapter2.security_lab`. To add the live model comparison, set `DEEPSEEK_API_KEY` in your environment and add `--model`. The model comparison sends the synthetic local fixture to DeepSeek.

For the Chapter 3 Confirm board loop, run `.venv/bin/python -m chapter3.raw_loop` with a scripted choice, or add `--model` with `DEEPSEEK_API_KEY` set. The JSONL trace records permission, action, and verification separately.

Run `.venv/bin/python -m chapter3.evidence_lab` for the local approval and outcome checks. The fixture tests blocked Pay, Delete, and Submit actions, a payment reconciled through Orders, a misleading Saved message followed by an HTTP failure, and a verified CSV download. This run uses scripted choices and makes no model calls.

Run `.venv/bin/python -m chapter3.mini_eval` for the fixed five-case browser regression suite. It uses scripted choices. `outputs/mini-eval.jsonl` records each verdict and the suite pass rate, elapsed time, captured browser action attempts, and locally counted index or prepared prompt tokens. Those token counts measure context size. The run makes zero model calls. Fixture setup actions are excluded from the action count.

Add `--compare` to run the same five cases with and without pre-click feedback. Both runs verify the same outcomes. The feedback variant checks which element would receive the click and dismisses the known practice overlay before sending the click. The comparison row records the pass-rate and action-count deltas.

## Chapter 4 failure audit

`.venv/bin/python -m chapter4.error_audit --live` runs a fixed single-turn probe rotation against the local fixtures and public demo pages. Set `DEEPSEEK_API_KEY` first or pass `--env-file path/to/local.env`. The collector stops after 30 classified failures or 72 total attempts by default. It makes at most one model call per attempt and skips the call when the evaluator already proved the target was missing from the initial index. Public-page probes only verify the proposed target. The only attempted click is on the known local overlay fixture.

`outputs/error-audit.jsonl` records each attempt and the exact denominator of the bucket percentages. Unclassified attempts and successful target selections are reported separately. This suite deliberately includes known blockers and measures this fixed rotation. It does not estimate failure frequencies on arbitrary websites.

If the original raw Chapter 0 failure artifacts are locally available, run `.venv/bin/python -m chapter4.error_audit --legacy-dir path/to/failures` for the historical cohort. It does not launch Chromium or call a model.

Run `.venv/bin/python -m chapter4.stall_lab` to check the stall detector without model calls. The harmless no-op fixture stops after two successful clicks with unchanged URL and index. The working control checks that a separately verified success takes precedence over the hash. Records go to `outputs/stall-lab.jsonl`.

Run `.venv/bin/python -m chapter4.vision_lab` for the numbered-screenshot recovery lab. A healthy turn uses no screenshot; two local recovery cases use the numbered view after a known perception miss or a stall. The default chooses marks by script. Add `--model` with `DEEPSEEK_API_KEY` set, or pass `--env-file path/to/local.env`, to try one vision call for each recovery case. Only screenshots of the local practice fixture go to the model. The trace and screenshots are stored under `outputs/`.

Run `.venv/bin/python -m chapter4.memory_lab` to compare full and compact memory over the same synthetic 24-turn replay. The loop keeps the latest six routine notes and protects attempted effects, failed attempts, active blockers, verified values, and tab references for the duration of the workflow. Protected evidence can still grow. Keep the same memory instance when continuing a workflow in the same process.

Add `--browser` to compare the five scripted cases with a saved Chapter 3 ACI baseline from `chapter3.mini_eval --compare`. By default it reads `outputs/mini-eval.jsonl` and writes to `outputs/memory-lab.jsonl`. Use `--chapter3-log` to select a historical log. The synthetic replay measures long-history token savings. The five-case suite checks browser behavior on short workflows. Both use zero model calls.

Run `.venv/bin/python -m chapter4.modal_lab --pairs 1` to smoke-test recovery from a stalled modal. Add `--model` for the live comparison and set `DEEPSEEK_API_KEY` or pass `--env-file path/to/local.env`. The default four matched pairs per modal type make 16 recovery calls in live mode. Each pair starts in fresh browser contexts with identical modal controls. One arm gets the index and high reasoning effort. The other gets a numbered screenshot with thinking disabled. Arm order and button position alternate between pairs. The recovery guard only permits the close control on the local fixture.

`outputs/modal-lab.jsonl` records recovery verdicts, latency, provider token usage and peak/off-peak cost estimates using the published [DeepSeek Flash rates](https://api-docs.deepseek.com/quick_start/pricing/). Scripted runs check the harness. Live runs compare two recovery strategies that differ in both the evidence and the reasoning setting. Treat the small sample as a check on these fixtures.

To rerun Chapter 0, set `DEEPSEEK_API_KEY` and run `.venv/bin/python baseline.py --run` followed by `.venv/bin/python selector_trials.py`. Start with no local `results.csv`. Chapter 0 uses public demo pages and submits only the published test credentials for its demo login.

## Chapter 5 — Durability, Replay, Trace Viewer & Human Takeover

See [chapter5/README.md](chapter5/README.md) for full details. Quick offline checks and Trace Viewer:

```sh
.venv/bin/python -m chapter5.telemetry_lab
.venv/bin/python -m chapter5.replay_lab
.venv/bin/python -m chapter5.viewer_lab
.venv/bin/python -m chapter5.takeover_lab
.venv/bin/python -m chapter5.viewer
```

## Chapter 6 — Evals, Unit Economics, Fast-Paths & the Bitter Lesson

See [chapter6/README.md](chapter6/README.md) for full details and the 3-way benchmark curve. All five verification labs run offline with zero API key:

```sh
.venv/bin/python -m chapter6.eval_lab
.venv/bin/python -m chapter6.cache_lab
.venv/bin/python -m chapter6.router_lab
.venv/bin/python -m chapter6.fast_path_lab
.venv/bin/python -m chapter6.bitter_lesson_lab
```

## Benchmark data

- [Chapter 0 baseline metrics](benchmarks/chapter0-baseline.csv) contains timing, token counts, and pass/fail results from 40 historical trials.
- [Chapter 6 Bitter Lesson metrics](benchmarks/chapter6-bitter-lesson.csv) compares Pure-Pixel CUA, DOM-First Hybrid, and Hybrid + Deterministic Fast-Path across the 20-task suite.

Raw prompts, failure logs, screenshots, page snapshots, and browser storage remain local under `outputs/`.
