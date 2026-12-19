# Browser Agent Trace Viewer & Durability Engine (`observability/`)

A zero-dependency local trace inspector, crash-safe effect ledger, time-travel branch replayer, run differ, and Chrome DevTools Protocol (CDP) live-takeover console for browser agents.

## Quickstart (No API Key Required)

```bash
# 1. Seed a parent + forked-branch trace under outputs/runs/
.venv/bin/python -m observability.viewer_seed

# 2. Launch the Trace Viewer web UI (default host 127.0.0.1, port 8780)
.venv/bin/python -m observability.viewer --port 8780
```

Open the printed local address on port `8780` in your browser to:
- Inspect each turn's viewport screenshot with **toggleable numbered bounding boxes** (`mark_map.json`).
- View the exact compressed model input (`index.txt`), `working_memory.json`, durable `ledger.jsonl`, and OpenTelemetry `spans.jsonl`.
- **Fork & Replay** from any Step `N` with automatic `409 Conflict` protection whenever a remote side effect was already dispatched.
- Run a **Side-by-Side Diff** between parent and branch runs (verdict delta, first diverging step, token delta, latency delta).

## Open Trace Directory Contract

Point `--runs-root` at any directory matching this layout to inspect traces from any browser agent:

```text
runs/<run_id>/
  run.json                 # {"run_id", "created_at", "parent_run_id?", "forked_from_step?"}
  ledger.jsonl             # Append-only os.fsync pending/confirmed/failed side-effect events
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

## Verification Suite

```bash
.venv/bin/python -m observability.checkpoint_check  # Turn checkpoints + crash-safe durable ledger (live Chromium)
.venv/bin/python -m observability.telemetry_check   # OpenTelemetry GenAI span tree & token reconciliation
.venv/bin/python -m observability.replay_check      # Step-N branch replay + RemoteSideEffectWarning guard
.venv/bin/python -m observability.viewer_seed       # Trace Viewer API + Side-by-Side Diff + demo seed
.venv/bin/python -m observability.takeover_check    # PAUSE_FOR_HUMAN + CDP screencast/input + resume contract
```
