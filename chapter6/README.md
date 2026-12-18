# Chapter 6 — Evals, Unit Economics, Deterministic Fast-Paths & the Bitter Lesson

Chapter 6 measures reliability and **Cost-per-Successful-Task** (`total_spend / passed_trials`) across a fixed 20-task browser-agent benchmark, then drives cost and latency down systematically without giving up `pass@1` or `pass^k` consistency.

## Modules

| Milestone | Files | What it solves |
|---|---|---|
| **M1 — 20-Task Eval Harness** | `suite.py`, `eval_runner.py`, `eval_lab.py` | Measures `pass@1`, `pass^3`, failure taxonomy, p50/p95 latency, and `cost_per_success_usd` across 4 browser categories (`core_dom`, `ui_traps`, `long_horizon`, `safety_recovery`). Wires directly into Chapter 5 `CheckpointStore` + `SpanTracer`. |
| **M2 — Prefix-Stable Prompt Caching** | `prompt_cache.py`, `cache_lab.py` | Separates Zone 1 (byte-identical static contract) + Zone 2 (task goal) from Zone 3 (volatile turn/URL/index), eliminating KV-cache invalidation on turns 2..N. |
| **M3 — Tiered Model Router** | `router.py`, `router_lab.py` | Defaults mechanical clicks/fills to the fast tier and escalates to reasoning only on explicit runtime signals (`stall_recovery`, `vision_fallback`, `ambiguous_candidates`). |
| **M4 — Fast-Path & Self-Healing** | `fast_path.py`, `fast_path_lab.py` | Caches verified semantic locators by `(origin, workflow_id, step_index)` for zero-LLM repeat runs, waking the LLM for only the drifted step on UI mutation. |
| **M5 — Bitter Lesson Benchmark & Ch 4 Vision Fix** | `chapter4/vision.py`, `bitter_lesson.py`, `bitter_lesson_lab.py` | Promotes the numbered-vision `<canvas>` into the browser top layer via `popover="manual"` + `showPopover()` so marks paint above `dialog.showModal()`, adds `NumberedView.to_mark_map()`, and benchmarks Pure-Pixel CUA vs. DOM-First Hybrid vs. Hybrid+Fast-Path. |

## Run the Chapter 6 Labs (Offline, Zero API Key)

```bash
../.venv/bin/python -m chapter6.eval_lab
../.venv/bin/python -m chapter6.cache_lab
../.venv/bin/python -m chapter6.router_lab
../.venv/bin/python -m chapter6.fast_path_lab
../.venv/bin/python -m chapter6.bitter_lesson_lab
```

## Verified Cost-per-Successful-Task Curve (20 Tasks)

| Stage / Architecture | `pass@1` | `pass^k` | p50 Latency | Cost / Success | Delta vs. Pure-Pixel |
|---|---:|---:|---:|---:|---:|
| Pure-Pixel CUA (`pure_pixel_cua`) | 85.0% | 85.0% (`k=3`) | 1,740.0 ms | $0.01501 | 1.0x (baseline) |
| M1 Uncached Hybrid (`HybridPolicy`) | 100.0% | 100.0% (`k=3`) | 760.0 ms | $0.00418 | 3.6x cheaper |
| M2 Prefix-Cached (`PrefixCachedHybridPolicy`) | 100.0% | 100.0% (`k=3`) | 646.0 ms | $0.00257 | 5.8x cheaper |
| M3 Signal-Routed (`RoutedHybridPolicy`) | 100.0% | 100.0% (`k=3`) | 323.0 ms | $0.00065 | 23.2x cheaper |
| **M4 Hybrid + Fast-Path (10-run amortized)** | **100.0%** | **100.0% (`k=10`)** | **54.0 ms** | **$0.00007** | **205.6x cheaper** |

Sanitized benchmark results are stored in `benchmarks/chapter6-bitter-lesson.csv`. Any recorded eval run under `outputs/runs/` opens directly in the Chapter 5 Trace Viewer (`../.venv/bin/python -m chapter5.viewer`).
