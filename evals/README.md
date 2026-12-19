# Evaluation Engine, Unit Economics & Deterministic Fast-Path Runtime (`evals/`)

Measures browser-agent reliability (`pass@1`, `pass^k`) and **Cost-per-Successful-Task** (`total_spend / passed_trials`) across a fixed 20-task benchmark, then cuts cost and latency systematically without sacrificing reliability.

## Subsystems

| Component | Modules | Production Responsibility |
|---|---|---|
| **20-Task Eval Harness** | `suite.py`, `eval_runner.py`, `run_eval.py` | Measures `pass@1`, `pass^k`, failure taxonomy, p50/p95 latency, and `cost_per_success_usd` across `core_dom`, `ui_traps`, `long_horizon`, and `safety_recovery`. Writes compatible `CheckpointStore` + `SpanTracer` runs for the Trace Viewer. |
| **Prefix-Stable Prompt Cache** | `prompt_cache.py`, `run_cache_bench.py` | Separates Zone 1 (byte-identical static system/tool contract) and Zone 2 (task goal) from Zone 3 (volatile turn/URL/index), preserving KV-cache prefix hits across turns `2..N`. |
| **Signal-Driven Model Router** | `router.py`, `run_router_bench.py` | Routes mechanical clicks/fills to the fast tier and escalates to reasoning only on explicit runtime signals (`stall_recovery`, `vision_fallback`, `ambiguous_candidates`). |
| **Deterministic Fast-Path & Self-Healing** | `fast_path.py`, `run_fast_path_bench.py` | Caches verified semantic locators by `(origin, workflow_id, step_index)` for zero-LLM repeat execution, waking the LLM for only the drifted step when UI mutations occur. |
| **3-Way Architecture Benchmark & Top-Layer Vision** | `recovery/vision.py`, `bitter_lesson.py`, `run_bitter_lesson.py` | Promotes numbered-vision `<canvas>` into Chromium's top layer (`popover="manual"` + `showPopover()`) above `dialog.showModal()`, exports `mark_map.json`, and benchmarks Pure-Pixel CUA vs. DOM-First Hybrid vs. Hybrid+Fast-Path. |

## Verification Suite (Offline, Zero API Key)

```bash
.venv/bin/python -m evals.run_eval
.venv/bin/python -m evals.run_cache_bench
.venv/bin/python -m evals.run_router_bench
.venv/bin/python -m evals.run_fast_path_bench
.venv/bin/python -m evals.run_bitter_lesson
```

## Verified Cost-per-Successful-Task Curve (20 Tasks)

| Architecture / Stage | `pass@1` | `pass^k` | p50 Latency | Cost / Success | vs. Pure-Pixel |
|---|---:|---:|---:|---:|---:|
| Pure-Pixel CUA (`pure_pixel_cua`) | 85.0% | 85.0% (`k=3`) | 1,740.0 ms | $0.01501 | 1.0x |
| Uncached Hybrid (`HybridPolicy`) | 100.0% | 100.0% (`k=3`) | 760.0 ms | $0.00418 | 3.6x cheaper |
| Prefix-Cached (`PrefixCachedHybridPolicy`) | 100.0% | 100.0% (`k=3`) | 646.0 ms | $0.00257 | 5.8x cheaper |
| Signal-Routed (`RoutedHybridPolicy`) | 100.0% | 100.0% (`k=3`) | 323.0 ms | $0.00065 | 23.2x cheaper |
| **Hybrid + Fast-Path (10-run amortized)** | **100.0%** | **100.0% (`k=10`)** | **54.0 ms** | **$0.00007** | **205.6x cheaper** |

Sanitized benchmark data is exported to [`benchmarks/architecture-benchmark.csv`](../benchmarks/architecture-benchmark.csv). Recorded probe runs under `outputs/runs/` open directly in the Trace Viewer (`.venv/bin/python -m observability.viewer`).
