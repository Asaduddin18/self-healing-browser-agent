"""Tiered-router benchmark: compare all-fast, all-reasoning, and signal-routed policies on the 20-task suite."""

from pathlib import Path

from observability.telemetry import load_spans

from .eval_runner import EvalRunner
from .router import AllFastPolicy, AllReasoningPolicy, RoutedHybridPolicy
from .suite import build_suite

ROOT = Path(__file__).resolve().parents[1]


def main():
    tasks = build_suite()
    runs_root = ROOT / "outputs" / "runs"
    runner = EvalRunner(runs_root=runs_root, record_runs=False)

    fast_policy = AllFastPolicy()
    reasoning_policy = AllReasoningPolicy()
    routed_policy = RoutedHybridPolicy()

    fast_card = runner.run_suite(tasks, fast_policy, trials=3)
    reasoning_card = runner.run_suite(tasks, reasoning_policy, trials=3)
    routed_card = runner.run_suite(tasks, routed_policy, trials=3)

    # Verify quality & unit-economics invariants.
    assert fast_card.pass_at_1 < 1.0, "Expected all-fast policy to fail hard reasoning/vision tasks"
    assert reasoning_card.pass_at_1 == 1.0 and reasoning_card.pass_pow_k == 1.0
    assert routed_card.pass_at_1 == 1.0 and routed_card.pass_pow_k == 1.0, (
        f"Routed policy regressed: pass@1={routed_card.pass_at_1}, pass^3={routed_card.pass_pow_k}"
    )
    assert routed_policy.fast_turn_share >= 0.65, f"Expected >=65% fast turns, got {routed_policy.fast_turn_share}"
    assert routed_card.cost_per_success_usd < reasoning_card.cost_per_success_usd * 0.50, (
        "Expected routed policy to cut cost/success by >50% vs all-reasoning"
    )
    assert routed_card.p50_latency_ms < reasoning_card.p50_latency_ms * 0.60, (
        "Expected routed policy to cut p50 latency significantly vs all-reasoning"
    )

    # Verify SpanTracer records escalation reason on stall recovery task.
    stall_task = next(t for t in tasks if t.task_id == "safe_05_stall_loop_recovery")
    probe_runner = EvalRunner(runs_root=runs_root, record_runs=True)
    probe_trial = probe_runner.run_trial(stall_task, RoutedHybridPolicy(), trial_index=1)
    spans = load_spans(runs_root / probe_trial.run_id / "spans.jsonl")
    turn_spans = [s for s in spans if s["name"] == "agent.turn"]
    tiers = [s["attributes"].get("model.tier") for s in turn_spans]
    reasons = [s["attributes"].get("router.escalation_reason") for s in turn_spans]
    assert "fast" in tiers and "reasoning" in tiers, f"Expected mixed tiers in probe spans, got {tiers}"
    assert "stall_recovery" in reasons, f"Expected stall_recovery escalation in spans, got {reasons}"
    assert probe_trial.orphan_spans == 0

    cost_drop_pct = round((1.0 - routed_card.cost_per_success_usd / reasoning_card.cost_per_success_usd) * 100.0, 1)
    lat_drop_pct = round((1.0 - routed_card.p50_latency_ms / reasoning_card.p50_latency_ms) * 100.0, 1)

    print(f"{'Policy':<22} {'pass@1':>8} {'pass^3':>8} {'Fast%':>7} {'p50 ms':>9} {'Cost/Success':>14}")
    print("-" * 74)
    for label, card, pol in (
        ("all_fast", fast_card, fast_policy),
        ("all_reasoning_cached", reasoning_card, reasoning_policy),
        ("routed_hybrid_cached", routed_card, routed_policy),
    ):
        cps = f"${card.cost_per_success_usd:.5f}" if card.cost_per_success_usd is not None else "N/A"
        print(
            f"{label:<22} {card.pass_at_1:>7.1%} {card.pass_pow_k:>7.1%} "
            f"{pol.fast_turn_share:>6.1%} {card.p50_latency_ms:>9.1f} {cps:>14}"
        )

    print(f"\nRouted escalation breakdown: {routed_policy.escalation_counts}")
    print(f"All-fast failure taxonomy  : {fast_card.failure_taxonomy}")
    print(
        f"ROUTER BENCH PASS | routed_pass@1={routed_card.pass_at_1:.1%} | "
        f"fast_share={routed_policy.fast_turn_share:.1%} | "
        f"cost_drop_vs_reasoning=-{cost_drop_pct}% | p50_latency_drop=-{lat_drop_pct}% | "
        f"probe_tiers={tiers} | orphans={probe_trial.orphan_spans}"
    )


if __name__ == "__main__":
    main()
