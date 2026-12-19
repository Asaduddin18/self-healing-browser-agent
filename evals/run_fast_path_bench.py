"""Fast-path self-healing benchmark: verify 4-pass fast-path self-healing lifecycle and 10-run amortized economics."""

from dataclasses import replace
from pathlib import Path

from observability.telemetry import load_spans

from .eval_runner import EvalRunner
from .fast_path import FastPathCache, FastPathSelfHealingPolicy
from .router import RoutedHybridPolicy
from .suite import EvalTask, build_suite

ROOT = Path(__file__).resolve().parents[1]


def inject_step2_ui_drift(task: EvalTask) -> EvalTask:
    """Mutate step 2's locator ID and label to simulate production UI drift."""
    mutated_steps = list(task.steps)
    old = mutated_steps[1]
    mutated_steps[1] = replace(
        old,
        target_id="9",
        index_text="[1] textbox 'Email' (filled)\n[9] textbox 'Passphrase'\n[3] button 'Sign In'",
        state_hash=old.state_hash + "_drifted",
    )
    return replace(task, steps=tuple(mutated_steps))


def main():
    tasks = build_suite()
    runs_root = ROOT / "outputs" / "runs"
    cache_path = ROOT / "outputs" / "fast_path_cache.json"
    if cache_path.exists():
        cache_path.unlink()

    # --- Part 1: 4-Pass Lifecycle (Cold -> Warm -> UI Drift Heal -> Post-Heal Warm) ---
    lifecycle_cache = FastPathCache(cache_path)
    lifecycle_policy = FastPathSelfHealingPolicy(cache=lifecycle_cache)
    runner = EvalRunner(runs_root=runs_root, record_runs=False)
    login_task = tasks[0]
    drifted_login = inject_step2_ui_drift(login_task)

    p1 = runner.run_trial(login_task, lifecycle_policy, trial_index=1)
    p2 = runner.run_trial(login_task, lifecycle_policy, trial_index=2)
    p3 = runner.run_trial(drifted_login, lifecycle_policy, trial_index=3)
    p4 = runner.run_trial(drifted_login, lifecycle_policy, trial_index=4)

    assert p1.passed and p1.llm_calls == 3 and p1.fast_path_steps == 0
    assert p2.passed and p2.llm_calls == 0 and p2.fast_path_steps == 3 and p2.cost_usd == 0.0
    assert p3.passed and p3.llm_calls == 1 and p3.fast_path_steps == 2 and lifecycle_policy.healed_steps == 1
    assert p4.passed and p4.llm_calls == 0 and p4.fast_path_steps == 3 and p4.cost_usd == 0.0
    assert cache_path.exists() and len(FastPathCache(cache_path)) == 3

    print("=== 4-Pass Fast-Path & Self-Healing Lifecycle (dom_01_login_form) ===")
    print(f"{'Pass':<24} {'LLM Calls':>9} {'Fast-Path':>10} {'Latency ms':>11} {'Cost USD':>11}")
    print("-" * 70)
    for label, res in (
        ("Pass 1 (Cold LLM)", p1),
        ("Pass 2 (Warm Repeat)", p2),
        ("Pass 3 (Step 2 UI Drift)", p3),
        ("Pass 4 (Post-Heal Warm)", p4),
    ):
        print(f"{label:<24} {res.llm_calls:>9} {res.fast_path_steps:>10} {res.latency_ms:>11.1f} ${res.cost_usd:>10.6f}")

    # Verify SpanTracer records fast_path.used=True on a recorded warm run.
    probe_runner = EvalRunner(runs_root=runs_root, record_runs=True)
    probe_trial = probe_runner.run_trial(drifted_login, lifecycle_policy, trial_index=5)
    spans = load_spans(runs_root / probe_trial.run_id / "spans.jsonl")
    fp_spans = [s for s in spans if s["name"] == "agent.turn" and s["attributes"].get("fast_path.used") is True]
    assert len(fp_spans) == 3 and probe_trial.orphan_spans == 0

    # --- Part 2: 10-Run Amortized Suite Economics (20 tasks x 10 runs = 200 trials) ---
    routed_card = runner.run_suite(tasks, RoutedHybridPolicy(), trials=10)
    fp_policy = FastPathSelfHealingPolicy(cache=FastPathCache())
    fp_card = runner.run_suite(tasks, fp_policy, trials=10)

    assert fp_card.pass_at_1 == 1.0 and fp_card.pass_pow_k == 1.0
    amortized_drop_pct = round(
        (1.0 - fp_card.cost_per_success_usd / routed_card.cost_per_success_usd) * 100.0,
        1,
    )
    assert amortized_drop_pct >= 80.0, f"Expected >=80% amortized cost drop, got {amortized_drop_pct}%"

    print("\n=== 10-Run Amortized Economics (20 Tasks, 200 Trials) ===")
    print(
        f"Routed Hybrid (M3)        : pass^10={routed_card.pass_pow_k:.1%} | llm_calls={routed_card.total_llm_calls} "
        f"| p50_ms={routed_card.p50_latency_ms} | cost/success=${routed_card.cost_per_success_usd:.5f}"
    )
    print(
        f"Hybrid + Fast-Path (M4)   : pass^10={fp_card.pass_pow_k:.1%} | llm_calls={fp_card.total_llm_calls} "
        f"| fast_path_steps={fp_card.fast_path_steps} | p50_ms={fp_card.p50_latency_ms} "
        f"| cost/success=${fp_card.cost_per_success_usd:.5f} (-{amortized_drop_pct}%)"
    )

    print(
        f"FAST-PATH PASS | warm_llm_calls={p2.llm_calls} | drift_heal_llm_calls={p3.llm_calls} | "
        f"post_heal_llm_calls={p4.llm_calls} | amortized_10run_cost=${fp_card.cost_per_success_usd:.5f} "
        f"(-{amortized_drop_pct}%) | probe_fp_spans={len(fp_spans)} | orphans={probe_trial.orphan_spans}"
    )


if __name__ == "__main__":
    main()
