# Browser Agent Trace Viewer (Standalone Micro-Tool)

A zero-dependency local trace inspector, time-travel branch replayer, run differ, and CDP live-takeover console for browser agents.

## 2-Minute Quickstart (No API Key Needed)

```bash
# 1. Seed a realistic parent + forked-branch demo trace under outputs/runs/
../.venv/bin/python -m chapter5.viewer_lab

# 2. Launch the Trace Viewer web UI (default host 127.0.0.1, port 8780)
../.venv/bin/python -m chapter5.viewer --port 8780
```

Open the printed local address on port `8780` in your browser to:
- Inspect each turn's screenshot with **toggleable numbered bounding boxes** (`mark_map.json`).
- View the exact compressed model input (`index.txt`), `working_memory.json`, durable `ledger.jsonl`, and OpenTelemetry `spans.jsonl`.
- **Fork & Replay** from any Step `N` (with automatic `409 Conflict` remote side-effect protection).
- Run a **Side-by-Side Diff** between parent and branch runs (verdict delta, first diverging step, token delta, latency delta).

## Drop In Your Own Agent Traces

Point `--runs-root` at any directory following this open folder layout:

```text
runs/<run_id>/
  run.json                 # {"run_id", "created_at", "parent_run_id?", "forked_from_step?"}
  ledger.jsonl             # Append-only pending/confirmed/failed side-effect events
  spans.jsonl              # OpenTelemetry GenAI parent/child spans (gen_ai.usage.*, duration_ms)
  steps/
    001/
      checkpoint.json      # url, goal, state_hash, plan, guard, verify_verdict, verify_evidence
      index.txt            # Exact model-visible page representation
      screenshot.png       # Captured viewport
      storage_state.json   # Browser cookies + localStorage snapshot
      working_memory.json  # Compacted notes + protected ledger snapshot
      mark_map.json        # Optional {id: {x, y, width, height}} bounding-box overlay
```

## Verification Commands

```bash
../.venv/bin/python -m chapter5.checkpoint_lab  # M1: Turn checkpoints + crash-safe durable ledger (live Chromium)
../.venv/bin/python -m chapter5.telemetry_lab   # M2: OpenTelemetry GenAI span tree & token reconciliation
../.venv/bin/python -m chapter5.replay_lab      # M3: Step-N branch replay + RemoteSideEffectWarning guard
../.venv/bin/python -m chapter5.viewer_lab      # M4 & M5: Trace Viewer API + Side-by-Side Diff + demo seed
../.venv/bin/python -m chapter5.takeover_lab    # M6: PAUSE_FOR_HUMAN + CDP screencast/input + resume contract
```
