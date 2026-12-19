"""Prompt-cache benchmark: compare naive vs. prefix-stable prompt caching on 15-turn trace and 20-task suite."""

from pathlib import Path

from runtime.testbed import BASE_URL
from observability.telemetry import load_spans

from .eval_runner import EvalRunner, HybridPolicy
from .prompt_cache import PrefixCacheAuditor, PrefixCachedHybridPolicy, PromptAssembler
from .suite import MODEL_PRICING_USD_PER_1M, build_suite

ROOT = Path(__file__).resolve().parents[1]


def _input_cost_usd(total_tokens: int, cached_tokens: int, tier: str = "reasoning") -> float:
    rates = MODEL_PRICING_USD_PER_1M[tier]
    uncached = max(0, total_tokens - cached_tokens)
    return round(
        (uncached / 1_000_000.0) * rates["input"] + (cached_tokens / 1_000_000.0) * rates["cached_input"],
        6,
    )


def run_15_turn_replay() -> tuple[dict, dict]:
    """Replay a 15-turn browser trace under naive vs. prefix-stable prompt layouts."""
    assembler = PromptAssembler()
    naive_auditor = PrefixCacheAuditor()
    stable_auditor = PrefixCacheAuditor()

    goal = "Reconcile 15 invoice pages, verify totals, and submit the approved batch."
    site_rules = "Never click Reset or Delete; verify backend HTTP 200 before marking done."

    for turn in range(1, 16):
        url = f"{BASE_URL}/invoices?page={turn}"
        index_text = (
            f"[1] heading 'Invoice Batch Page {turn}'\n"
            f"[2] cell 'Subtotal: {turn * 14.50:.2f}'\n"
            f"[3] button 'Next Page'\n"
            f"[4] button 'Confirm Batch'"
        )
        memory_summary = f"completed_pages={turn - 1}, running_total={(turn - 1) * 14.50:.2f}"
        ts = f"2026-12-18T10:{turn:02d}:00Z"

        naive_layout = assembler.build_naive(
            goal=goal,
            site_rules=site_rules,
            turn=turn,
            url=url,
            index_text=index_text,
            memory_summary=memory_summary,
            timestamp_iso=ts,
        )
        stable_layout = assembler.build_stable(
            goal=goal,
            site_rules=site_rules,
            turn=turn,
            url=url,
            index_text=index_text,
            memory_summary=memory_summary,
        )
        naive_auditor.observe(naive_layout, turn_index=turn)
        stable_auditor.observe(stable_layout, turn_index=turn)

    naive_sum = naive_auditor.summary()
    stable_sum = stable_auditor.summary()
    naive_sum["input_cost_usd"] = _input_cost_usd(naive_sum["total_input_tokens"], naive_sum["total_cached_tokens"])
    stable_sum["input_cost_usd"] = _input_cost_usd(stable_sum["total_input_tokens"], stable_sum["total_cached_tokens"])
    return naive_sum, stable_sum


def main():
    naive_15, stable_15 = run_15_turn_replay()

    assert naive_15["total_cached_tokens"] == 0, f"Expected 0 cached tokens on naive layout, got {naive_15}"
    assert stable_15["warm_prefix_stability"] == 1.0, f"Expected 100% warm prefix stability, got {stable_15}"
    assert stable_15["overall_cache_hit_ratio"] >= 0.70, f"Expected >=70% cache hit ratio, got {stable_15}"

    input_cost_reduction = round(
        (1.0 - (stable_15["input_cost_usd"] / naive_15["input_cost_usd"])) * 100.0,
        1,
    )

    # Run full 20-task x 3-trial suite comparison (baseline uncached vs. prefix-cached).
    tasks = build_suite()
    runs_root = ROOT / "outputs" / "runs"
    runner = EvalRunner(runs_root=runs_root, record_runs=False)
    baseline_card = runner.run_suite(tasks, HybridPolicy(), trials=3)
    cached_policy = PrefixCachedHybridPolicy()
    cached_card = runner.run_suite(tasks, cached_policy, trials=3)

    assert cached_card.pass_at_1 == baseline_card.pass_at_1 == 1.0
    assert cached_card.pass_pow_k == baseline_card.pass_pow_k == 1.0
    assert cached_card.total_cached_tokens > 0

    # Verify SpanTracer records cached_input_tokens on a recorded multi-step task.
    probe_runner = EvalRunner(runs_root=runs_root, record_runs=True)
    probe_policy = PrefixCachedHybridPolicy()
    probe_trial = probe_runner.run_trial(tasks[0], probe_policy, trial_index=1)
    spans = load_spans(runs_root / probe_trial.run_id / "spans.jsonl")
    cached_spans = [
        s for s in spans
        if s["name"] == "gen_ai.chat" and s["attributes"].get("gen_ai.usage.cached_input_tokens", 0) > 0
    ]
    assert len(cached_spans) >= 2, f"Expected cached tokens on turns 2..N, got {len(cached_spans)}"
    assert probe_trial.orphan_spans == 0

    print("=== 15-Turn Browser Trace Replay ===")
    print(
        f"Naive  : total_in={naive_15['total_input_tokens']} | cached={naive_15['total_cached_tokens']} "
        f"({naive_15['overall_cache_hit_ratio']:.1%}) | warm_stable={naive_15['warm_prefix_stability']:.1%} "
        f"| input_cost=${naive_15['input_cost_usd']:.6f}"
    )
    print(
        f"Stable : total_in={stable_15['total_input_tokens']} | cached={stable_15['total_cached_tokens']} "
        f"({stable_15['overall_cache_hit_ratio']:.1%}) | warm_stable={stable_15['warm_prefix_stability']:.1%} "
        f"| input_cost=${stable_15['input_cost_usd']:.6f} (-{input_cost_reduction}%)"
    )

    suite_cache_ratio = round(cached_card.total_cached_tokens / cached_card.total_input_tokens, 4)
    print("\n=== 20-Task Suite (60 Trials) ===")
    print(
        f"Uncached Baseline : pass@1={baseline_card.pass_at_1:.1%} | cost/success=${baseline_card.cost_per_success_usd:.5f}"
    )
    print(
        f"Prefix-Cached     : pass@1={cached_card.pass_at_1:.1%} | cache_hit={suite_cache_ratio:.1%} "
        f"| cost/success=${cached_card.cost_per_success_usd:.5f} | p50_ms={cached_card.p50_latency_ms}"
    )

    print(
        f"CACHE BENCH PASS | replay_warm_stability={stable_15['warm_prefix_stability']:.1%} | "
        f"replay_cache_hit={stable_15['overall_cache_hit_ratio']:.1%} | "
        f"replay_input_cost_drop=-{input_cost_reduction}% | "
        f"suite_cache_hit={suite_cache_ratio:.1%} | "
        f"probe_cached_spans={len(cached_spans)} | orphans={probe_trial.orphan_spans}"
    )


if __name__ == "__main__":
    main()
