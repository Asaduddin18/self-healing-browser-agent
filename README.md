# Self-Healing Browser & UI Workflow Agent

A modular, Playwright-based browser-agent runtime, observability suite, and evaluation engine built for **reliable, low-cost, replayable web workflow automation**.

Instead of choosing between brittle Playwright scripts (which break on a single DOM change) and expensive pure-pixel agents (which burn tokens on every repeat run and miss backend failures), this runtime combines:

- **Accessibility-Tree Perception + Top-Layer Vision Fallback** — compresses deep tables from **48,791 → 78 tokens** (`99.84%` drop) while promoting numbered-vision overlays into Chromium's top layer (`popover="manual"` + `showPopover()`) so marks paint above native `<dialog>` modals.
- **Action Guardrails & Crash-Safe Effect Ledger** — blocks unauthorized destructive actions (`Pay`, `Delete`, `Reset`), catches optimistic UI `"Saved!"` banners hiding `HTTP 500` errors, and persists pending side effects via `os.fsync` before dispatch so process crashes never double-charge on `HTTP 202` timeouts.
- **Time-Travel Trace Viewer & CDP Human Takeover** — zero-dependency local inspector with per-turn checkpoints, OpenTelemetry GenAI spans, Step-N fork/replay (`409 Conflict` guard on remote writes), side-by-side run diffs, and live Chrome DevTools Protocol screencast/input handoff for 2FA/CAPTCHA walls.
- **Production Unit Economics** — 3-zone prefix-stable prompt caching, signal-driven fast/reasoning model routing, and a **deterministic fast-path selector cache** that executes repeat workflows at **zero LLM calls** and wakes the LLM only for the single step that drifts.

---

## Verified Unit-Economics & Reliability Curve (20-Task Suite)

| Architecture / Optimization Stage | `pass@1` | `pass^k` | p50 Latency | Cost / Success | vs. Pure-Pixel |
|---|---:|---:|---:|---:|---:|
| Pure-Pixel Computer-Use (`pure_pixel_cua`) | 85.0% | 85.0% (`k=3`) | 1,740.0 ms | $0.01501 | 1.0x |
| Uncached DOM-Hybrid (`HybridPolicy`) | 100.0% | 100.0% (`k=3`) | 760.0 ms | $0.00418 | 3.6x cheaper |
| + Prefix-Stable Prompt Cache (`PrefixCachedHybridPolicy`) | 100.0% | 100.0% (`k=3`) | 646.0 ms | $0.00257 | 5.8x cheaper |
| + Signal-Driven Tiered Router (`RoutedHybridPolicy`) | 100.0% | 100.0% (`k=3`) | 323.0 ms | $0.00065 | 23.2x cheaper |
| **+ Deterministic Fast-Path (10-run amortized)** | **100.0%** | **100.0% (`k=10`)** | **54.0 ms** | **$0.00007** | **205.6x cheaper** |

Raw benchmark CSVs: [`benchmarks/chapter6-bitter-lesson.csv`](benchmarks/chapter6-bitter-lesson.csv) · [`benchmarks/chapter0-baseline.csv`](benchmarks/chapter0-baseline.csv)

---

## 6-Layer System Architecture

| Layer | Package | Core Responsibilities | Verified Highlights |
|---|---|---|---|
| **1. Execution Harness** | `chapter1/` | Isolated Chromium runner (`shm_size: 2gb`), origin allowlists, event-before-action hooks, before/after captures, JSONL telemetry | `10/10` trap testbed pass; `HTTP 202` pay reconciled to 1 order |
| **2. Perception & Guardrails** | `chapter2/` | Numbered AXTree indexer (open Shadow DOM + nested iframes), stale-reference detection, action authorization guard | `48,791 → 78` tokens on deep table; virtualized slot reuse & `Reset` injection blocked |
| **3. Verification Loop** | `chapter3/` | `Look → Choose → Guard → Act → Verify` loop, network-backed post-condition checks, pre-click ACI overlay checks, regression harness | `3/3` unapproved actions blocked; caught optimistic `Saved!` + `HTTP 500`; `5/5` suite pass |
| **4. Recovery & Memory** | `chapter4/` | Failure taxonomy auditor, no-op stall detector, top-layer numbered vision (`showPopover()`), working-memory compaction | Stall stops after `2` no-op clicks; 24-turn memory `785 → 281` tokens (`-64.2%`) |
| **5. Durability, Replay & Takeover** | `chapter5/` | `os.fsync` append-only effect ledger, per-turn checkpoints, OTel GenAI spans, Step-N fork/replay (`409` guard), Trace Viewer, CDP human takeover | Crash-restart blocked duplicate Pay in `0.702 ms`; `0` orphan spans; live CDP cookie handoff |
| **6. Evals & Unit Economics** | `chapter6/` | 20-task `pass@1`/`pass^k` harness, 3-zone prefix KV-cache auditor, fast/reasoning router, self-healing fast-path cache, 3-way Bitter Lesson benchmark | `78.5%` cache hit (`-59.8%` input cost); `81.6%` fast-tier turns; `0` LLM calls on warm runs, `1`-step heal on UI drift |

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
# Evaluation harness, prefix caching, tiered router, fast-path self-healing, and Bitter Lesson benchmark
.venv/bin/python -m chapter6.eval_lab
.venv/bin/python -m chapter6.cache_lab
.venv/bin/python -m chapter6.router_lab
.venv/bin/python -m chapter6.fast_path_lab
.venv/bin/python -m chapter6.bitter_lesson_lab

# Durability, OTel telemetry, Step-N replay, and CDP takeover verification
.venv/bin/python -m chapter5.telemetry_lab
.venv/bin/python -m chapter5.replay_lab
.venv/bin/python -m chapter5.viewer_lab
.venv/bin/python -m chapter5.takeover_lab
```

### 2. Launch the Local Trace Viewer

```sh
.venv/bin/python -m chapter5.viewer_lab      # Seed parent + forked-branch traces under outputs/runs/
.venv/bin/python -m chapter5.viewer --port 8780
```

Inspect screenshots with toggleable `mark_map.json` bounding boxes, compressed `index.txt`, `working_memory.json`, `ledger.jsonl`, OpenTelemetry `spans.jsonl`, **Fork & Replay** from any step (with `409 Conflict` side-effect protection), and **Side-by-Side Diff** between runs. See [`chapter5/README.md`](chapter5/README.md) for the open trace folder schema.

### 3. Run Browser Regression & Docker Isolation Checks

```sh
# Local 5-case browser regression (baseline vs. ACI overlay precheck)
.venv/bin/python -m chapter3.mini_eval --compare
.venv/bin/python -m chapter4.memory_lab

# Isolated Docker runner (2 GB /dev/shm)
RUNNER_UID="$(id -u)" RUNNER_GID="$(id -g)" docker compose run --build --rm runner
RUNNER_UID="$(id -u)" RUNNER_GID="$(id -g)" docker compose run --rm runner python -m chapter1.testbed
RUNNER_UID="$(id -u)" RUNNER_GID="$(id -g)" docker compose run --rm runner python -m chapter2.stress_lab
```

### 4. Live Model Runs (Optional)

Set `DEEPSEEK_API_KEY` in your environment to run live model evaluations on the local fixtures:

```sh
.venv/bin/python -m chapter2.security_lab --model
.venv/bin/python -m chapter3.raw_loop --model
.venv/bin/python -m chapter4.vision_lab --model
.venv/bin/python -m chapter4.modal_lab --pairs 1 --model
```

---

## Architecture & Engineering Documentation

- **Trace Viewer & Durability Reference:** [`chapter5/README.md`](chapter5/README.md)
- **Evals, Fast-Path & Unit Economics Reference:** [`chapter6/README.md`](chapter6/README.md)
- **Systems Architecture Playbook:** [`docs/AGENTIC_SYSTEMS_PLAYBOOK.md`](docs/AGENTIC_SYSTEMS_PLAYBOOK.md)
- **AI Engineering Principles:** [`docs/AI_ENGINEERING_PRINCIPLES_GUIDE.md`](docs/AI_ENGINEERING_PRINCIPLES_GUIDE.md)

## Target Use Case & Scope

This architecture is designed for **repeating B2B and operational web workflows on portals without APIs** (vendor/ERP portals, invoice/order reconciliation, compliance dashboards, internal admin tools) where idempotency, auditability, and per-run unit economics matter.

- **Modular runtime, not a hosted SaaS:** Subsystems are structured as independently testable Python packages (`chapter1`–`chapter6`) with zero external service dependencies; raw traces, screenshots, and `storage_state.json` stay strictly local under `outputs/` (`.gitignore`d).
- **Human-in-the-loop by design:** Anti-bot challenges, CAPTCHAs, and 2FA prompts are handled via explicit `PAUSE_FOR_HUMAN` CDP takeover rather than anti-bot bypasses.
