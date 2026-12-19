# Self-Healing Browser & UI Workflow Agent

A modular, Playwright-based browser-agent runtime, observability suite, and evaluation engine built for **reliable, low-cost, replayable web workflow automation**.

Instead of choosing between brittle Playwright scripts (which break on a single DOM change) and expensive pure-pixel agents (which burn tokens on every repeat run and miss backend failures), this runtime combines:

- **Accessibility-Tree Perception + Top-Layer Vision Fallback** (`perception/`, `recovery/`) — compresses deep tables from **48,791 → 78 tokens** (`99.84%` drop) while promoting numbered-vision overlays into Chromium's top layer (`popover="manual"` + `showPopover()`) so marks paint above native `<dialog>` modals.
- **Action Guardrails & Crash-Safe Effect Ledger** (`agent_loop/`, `observability/`) — blocks unauthorized destructive actions (`Pay`, `Delete`, `Reset`), catches optimistic UI `"Saved!"` banners hiding `HTTP 500` errors, and persists pending side effects via `os.fsync` before dispatch so process crashes never double-charge on `HTTP 202` timeouts.
- **Time-Travel Trace Viewer & CDP Human Takeover** (`observability/`) — zero-dependency local inspector with per-turn checkpoints, OpenTelemetry GenAI spans, Step-N fork/replay (`409 Conflict` guard on remote writes), side-by-side run diffs, and live Chrome DevTools Protocol screencast/input handoff for 2FA/CAPTCHA walls.
- **Production Unit Economics** (`evals/`) — 3-zone prefix-stable prompt caching, signal-driven fast/reasoning model routing, and a **deterministic fast-path selector cache** that executes repeat workflows at **zero LLM calls** and wakes the LLM only for the single step that drifts.

---

## Verified Unit-Economics & Reliability Curve (20-Task Suite)

| Architecture / Optimization Stage | `pass@1` | `pass^k` | p50 Latency | Cost / Success | vs. Pure-Pixel |
|---|---:|---:|---:|---:|---:|
| Pure-Pixel Computer-Use (`pure_pixel_cua`) | 85.0% | 85.0% (`k=3`) | 1,740.0 ms | $0.01501 | 1.0x |
| Uncached DOM-Hybrid (`HybridPolicy`) | 100.0% | 100.0% (`k=3`) | 760.0 ms | $0.00418 | 3.6x cheaper |
| + Prefix-Stable Prompt Cache (`PrefixCachedHybridPolicy`) | 100.0% | 100.0% (`k=3`) | 646.0 ms | $0.00257 | 5.8x cheaper |
| + Signal-Driven Tiered Router (`RoutedHybridPolicy`) | 100.0% | 100.0% (`k=3`) | 323.0 ms | $0.00065 | 23.2x cheaper |
| **+ Deterministic Fast-Path (10-run amortized)** | **100.0%** | **100.0% (`k=10`)** | **54.0 ms** | **$0.00007** | **205.6x cheaper** |

Raw benchmark CSVs: [`benchmarks/architecture-benchmark.csv`](benchmarks/architecture-benchmark.csv) · [`benchmarks/html-baseline.csv`](benchmarks/html-baseline.csv)

---

## Repository Architecture

| Package | Core Responsibilities | Key Modules |
|---|---|---|
| **`runtime/`** | Isolated Chromium runner (`shm_size: 2gb`), origin allowlists, event-before-action hooks, before/after captures, JSONL telemetry | `runner.py`, `browser_events.py`, `capture.py`, `metrics.py`, `testbed.py` |
| **`perception/`** | Numbered AXTree indexer (open Shadow DOM + nested iframes), stale-reference detection, action authorization guardrails, virtualized-DOM stress checks | `indexer.py`, `guardrails.py`, `virtualized_stress.py`, `benchmark.py` |
| **`agent_loop/`** | `Look → Choose → Guard → Act → Verify` execution loop, ACI pre-click overlay checks, payment/optimistic-UI verification, 5-case browser regression suite | `loop.py`, `aci.py`, `verification.py`, `regression_suite.py` |
| **`recovery/`** | Failure taxonomy auditor, no-op stall detector, top-layer numbered vision (`showPopover()`), working-memory compaction, modal recovery | `error_audit.py`, `stall.py`, `vision.py`, `memory.py`, `modal_recovery.py` |
| **`observability/`** | `os.fsync` append-only effect ledger, per-turn checkpoints, OTel GenAI spans, Step-N fork/replay (`409` guard), Trace Viewer UI, run diff, CDP human takeover | `ledger.py`, `checkpoint.py`, `telemetry.py`, `replay.py`, `diff.py`, `viewer.py`, `takeover.py` |
| **`evals/`** | 20-task `pass@1`/`pass^k` harness, 3-zone prefix KV-cache auditor, fast/reasoning router, self-healing fast-path selector cache, 3-way architecture benchmark | `suite.py`, `eval_runner.py`, `prompt_cache.py`, `router.py`, `fast_path.py`, `bitter_lesson.py` |

---

## Quickstart

Requires Python 3.11+ and Playwright Chromium.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m playwright install chromium
mkdir -p outputs
```

### 1. Run the Offline Verification & Benchmark Suite (Zero API Key)

```sh
# Evaluation harness, prefix caching, tiered router, fast-path self-healing, and 3-way benchmark
.venv/bin/python -m evals.run_eval
.venv/bin/python -m evals.run_cache_bench
.venv/bin/python -m evals.run_router_bench
.venv/bin/python -m evals.run_fast_path_bench
.venv/bin/python -m evals.run_bitter_lesson

# Durability, OTel telemetry, Step-N replay, Trace Viewer seed, and CDP takeover verification
.venv/bin/python -m observability.telemetry_check
.venv/bin/python -m observability.replay_check
.venv/bin/python -m observability.viewer_seed
.venv/bin/python -m observability.takeover_check
```

### 2. Launch the Local Trace Viewer

```sh
.venv/bin/python -m observability.viewer_seed      # Seed parent + forked-branch traces under outputs/runs/
.venv/bin/python -m observability.viewer --port 8780
```

Inspect screenshots with toggleable `mark_map.json` bounding boxes, compressed `index.txt`, `working_memory.json`, `ledger.jsonl`, OpenTelemetry `spans.jsonl`, **Fork & Replay** from any step (with `409 Conflict` side-effect protection), and **Side-by-Side Diff** between runs. See [`observability/README.md`](observability/README.md) for the open trace directory contract.

### 3. Run Browser Regression & Docker Isolation Checks

```sh
# Local 5-case browser regression (baseline vs. ACI overlay precheck) & memory compaction benchmark
.venv/bin/python -m agent_loop.regression_suite --compare
.venv/bin/python -m recovery.memory_bench

# Isolated Docker runner (2 GB /dev/shm)
RUNNER_UID="$(id -u)" RUNNER_GID="$(id -g)" docker compose run --build --rm runner
RUNNER_UID="$(id -u)" RUNNER_GID="$(id -g)" docker compose run --rm runner python -m runtime.testbed
RUNNER_UID="$(id -u)" RUNNER_GID="$(id -g)" docker compose run --rm runner python -m perception.virtualized_stress
```

### 4. Live Model Runs (Optional)

Set `DEEPSEEK_API_KEY` in your environment to run live model evaluations on the local fixtures:

```sh
.venv/bin/python -m perception.guardrails --model
.venv/bin/python -m agent_loop.loop --model
.venv/bin/python -m recovery.vision_check --model
.venv/bin/python -m recovery.modal_recovery --pairs 1 --model
```

---

## Documentation

- **Trace Viewer & Durability Reference:** [`observability/README.md`](observability/README.md)
- **Evals, Fast-Path & Unit Economics Reference:** [`evals/README.md`](evals/README.md)
- **Systems Architecture Playbook:** [`docs/AGENTIC_SYSTEMS_PLAYBOOK.md`](docs/AGENTIC_SYSTEMS_PLAYBOOK.md)
- **AI Engineering Principles:** [`docs/AI_ENGINEERING_PRINCIPLES_GUIDE.md`](docs/AI_ENGINEERING_PRINCIPLES_GUIDE.md)
- **Architecture Notes:** [`docs/ARCHITECTURE_NOTES.md`](docs/ARCHITECTURE_NOTES.md)

## Target Use Case & Scope

This architecture is designed for **repeating B2B and operational web workflows on portals without APIs** (vendor/ERP portals, invoice/order reconciliation, compliance dashboards, internal admin tools) where idempotency, auditability, and per-run unit economics matter.

- **Modular runtime, not a hosted SaaS:** Subsystems are structured as independently testable Python packages (`runtime`, `perception`, `agent_loop`, `recovery`, `observability`, `evals`) with zero external service dependencies; raw traces, screenshots, and `storage_state.json` stay strictly local under `outputs/` (`.gitignore`d).
- **Human-in-the-loop by design:** Anti-bot challenges, CAPTCHAs, and 2FA prompts are handled via explicit `PAUSE_FOR_HUMAN` CDP takeover rather than anti-bot bypasses.
