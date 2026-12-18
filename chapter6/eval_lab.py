"""Milestone 1 lab: run the 20-task evaluation suite and verify scorecard + Trace Viewer integration."""

import argparse
from pathlib import Path

from .eval_runner import EvalRunner, HybridPolicy, save_scorecard
from .suite import CATEGORIES, build_suite

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=3, help="Trials per task (for pass^k consistency)")
    parser.add_argument("--category", choices=CATEGORIES, default=None, help="Optional single category filter")
    parser.add_argument("--record-runs", action="store_true", help="Record full Chapter 5 checkpoints for all trials")
    parser.add_argument("--out", type=Path, default=ROOT / "outputs" / "chapter6_eval.json")
    args = parser.parse_args()

    tasks = build_suite()
    if args.category:
        tasks = [t for t in tasks if t.category == args.category]

    runs_root = ROOT / "outputs" / "runs"
    runner = EvalRunner(runs_root=runs_root, record_runs=args.record_runs)
    policy = HybridPolicy()
    scorecard = runner.run_suite(tasks, policy, trials=args.trials)

    # Always verify Chapter 5 CheckpointStore + SpanTracer integration on at least one recorded run.
    probe_runner = EvalRunner(runs_root=runs_root, record_runs=True)
    probe_trial = probe_runner.run_trial(tasks[0], policy, trial_index=1)
    assert probe_trial.run_id is not None, "Expected recorded run_id"
    assert probe_trial.span_count > 0, "Expected emitted OTel spans"
    assert probe_trial.orphan_spans == 0, f"Found {probe_trial.orphan_spans} orphan spans"
    assert (runs_root / probe_trial.run_id / "steps" / "001" / "checkpoint.json").exists()

    csv_path = args.out.with_suffix(".csv")
    save_scorecard(scorecard, args.out, csv_path)

    print(f"{'Category':<18} {'Tasks':>5} {'pass@1':>8} {'pass^' + str(args.trials):>8} {'Cost/Success':>14}")
    print("-" * 58)
    for cat, stats in scorecard.per_category.items():
        cps = f"${stats['cost_per_success_usd']:.5f}" if stats["cost_per_success_usd"] is not None else "N/A"
        print(f"{cat:<18} {stats['tasks']:>5} {stats['pass_at_1']:>7.1%} {stats['pass_pow_k']:>7.1%} {cps:>14}")

    assert scorecard.task_count == len(tasks)
    assert scorecard.total_trials == len(tasks) * args.trials
    assert scorecard.pass_at_1 == 1.0, f"Expected 100% baseline scripted pass@1, got {scorecard.pass_at_1}"
    assert scorecard.pass_pow_k == 1.0, f"Expected 100% pass^{args.trials}, got {scorecard.pass_pow_k}"

    print(
        f"Milestone 1 PASS | tasks={scorecard.task_count} | trials={scorecard.total_trials} | "
        f"pass@1={scorecard.pass_at_1:.1%} | pass^{args.trials}={scorecard.pass_pow_k:.1%} | "
        f"cost_per_success=${scorecard.cost_per_success_usd:.5f} | p50_ms={scorecard.p50_latency_ms} | "
        f"probe_run={probe_trial.run_id} | probe_spans={probe_trial.span_count} | orphans={probe_trial.orphan_spans}"
    )


if __name__ == "__main__":
    main()
