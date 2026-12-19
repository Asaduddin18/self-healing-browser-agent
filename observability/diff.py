"""Side-by-side run diffing for parent and forked branch checkpoints."""

import json
from pathlib import Path

from .checkpoint import CheckpointStore
from .telemetry import load_spans, summarize_spans


def _load_run_bundle(runs_root: Path, run_id: str) -> dict:
    store = CheckpointStore(runs_root, run_id=run_id)
    meta = json.loads(store.meta_path.read_text(encoding="utf-8"))
    turns = {step: store.load_turn(step) for step in store.list_turns()}
    spans = load_spans(store.run_dir / "spans.jsonl")
    span_summary = summarize_spans(spans)
    ordered_steps = sorted(turns)
    final_verdict = turns[ordered_steps[-1]]["verify_verdict"] if ordered_steps else "empty"
    return {
        "run_id": run_id,
        "meta": meta,
        "turns": turns,
        "ordered_steps": ordered_steps,
        "final_verdict": final_verdict,
        "span_summary": span_summary,
    }


def _step_signature(turn: dict | None) -> tuple | None:
    if turn is None:
        return None
    plan = turn.get("plan") or {}
    guard = turn.get("guard") or {}
    return (
        plan.get("action"),
        plan.get("element_id", plan.get("target")),
        guard.get("authorization"),
        turn.get("verify_verdict"),
    )


def diff_runs(runs_root: Path, run_a_id: str, run_b_id: str) -> dict:
    """Compare two runs step-by-step on verdicts, actions, tokens, and latency."""
    a = _load_run_bundle(runs_root, run_a_id)
    b = _load_run_bundle(runs_root, run_b_id)

    all_steps = sorted(set(a["ordered_steps"]) | set(b["ordered_steps"]))
    first_diverging_step = None
    step_pairs = []

    for step in all_steps:
        turn_a = a["turns"].get(step)
        turn_b = b["turns"].get(step)
        diverged = _step_signature(turn_a) != _step_signature(turn_b)
        if diverged and first_diverging_step is None:
            first_diverging_step = step
        step_pairs.append({
            "step": step,
            "diverged": diverged,
            "a": {
                "url": turn_a["url"],
                "plan": turn_a["plan"],
                "guard": turn_a["guard"],
                "verify_verdict": turn_a["verify_verdict"],
            } if turn_a else None,
            "b": {
                "url": turn_b["url"],
                "plan": turn_b["plan"],
                "guard": turn_b["guard"],
                "verify_verdict": turn_b["verify_verdict"],
            } if turn_b else None,
        })

    fork_step = b["meta"].get("forked_from_step") if b["meta"].get("parent_run_id") == run_a_id else (
        a["meta"].get("forked_from_step") if a["meta"].get("parent_run_id") == run_b_id else None
    )
    sa, sb = a["span_summary"], b["span_summary"]
    return {
        "run_a": run_a_id,
        "run_b": run_b_id,
        "forked_from_step": fork_step,
        "first_diverging_step": first_diverging_step,
        "verdict_a": a["final_verdict"],
        "verdict_b": b["final_verdict"],
        "steps_a": len(a["ordered_steps"]),
        "steps_b": len(b["ordered_steps"]),
        "step_delta": len(b["ordered_steps"]) - len(a["ordered_steps"]),
        "input_tokens_a": sa["input_tokens"],
        "input_tokens_b": sb["input_tokens"],
        "input_token_delta": sb["input_tokens"] - sa["input_tokens"],
        "output_tokens_a": sa["output_tokens"],
        "output_tokens_b": sb["output_tokens"],
        "output_token_delta": sb["output_tokens"] - sa["output_tokens"],
        "duration_ms_a": sa["root_duration_ms"],
        "duration_ms_b": sb["root_duration_ms"],
        "duration_delta_ms": round(sb["root_duration_ms"] - sa["root_duration_ms"], 3),
        "step_pairs": step_pairs,
    }
