"""Evaluation harness wired to Chapter 5 CheckpointStore and SpanTracer."""

import base64
import csv
import json
import statistics
from dataclasses import asdict, dataclass, field
from pathlib import Path
from uuid import uuid4

from runtime.testbed import BASE_URL
from observability.checkpoint import CheckpointStore
from observability.ledger import DurableWorkingMemory
from observability.telemetry import SpanTracer, load_spans, summarize_spans

from .suite import CATEGORIES, MODEL_PRICING_USD_PER_1M, EvalTask, StepSpec

# Valid 1x1 dark PNG so offline eval runs still open cleanly in Chapter 5 Trace Viewer.
_STUB_PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


class _StubContext:
    def storage_state(self) -> dict:
        return {"cookies": [], "origins": []}


class _EvalPageStub:
    """Minimal Playwright-Page-compatible stub for offline eval checkpoint recording."""

    def __init__(self, url: str):
        self.url = url
        self.context = _StubContext()

    def screenshot(self, *, path: Path, timeout: int = 5000):
        Path(path).write_bytes(_STUB_PNG_BYTES)


@dataclass
class PolicyDecision:
    """Decision returned by an agent policy for a single evaluation step."""

    action: str
    target_id: str
    model_tier: str = "reasoning"
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0
    llm_calls: int = 1
    cache_hit: bool = False
    fast_path_used: bool = False
    escalation_reason: str | None = None
    succeeded: bool = True
    failure_category: str = "none"


class HybridPolicy:
    """Default DOM-first hybrid policy used as the Milestone 1 evaluation baseline."""

    name = "dom_hybrid_baseline"

    def decide(self, task: EvalTask, step: StepSpec, *, trial_index: int, prior_stall: bool) -> PolicyDecision:
        # Baseline sends every turn to the reasoning tier without prefix caching or fast-path.
        return PolicyDecision(
            action=step.expected_action,
            target_id=step.target_id,
            model_tier="reasoning",
            input_tokens=step.base_input_tokens,
            cached_input_tokens=0,
            output_tokens=step.base_output_tokens,
            latency_ms=step.base_latency_ms,
            llm_calls=1,
            succeeded=True,
            failure_category="none",
        )


def compute_step_cost_usd(decision: PolicyDecision) -> float:
    """Compute USD cost for a single policy decision using reference tier pricing."""
    if decision.llm_calls == 0:
        return 0.0
    rates = MODEL_PRICING_USD_PER_1M.get(decision.model_tier, MODEL_PRICING_USD_PER_1M["reasoning"])
    uncached = max(0, decision.input_tokens - decision.cached_input_tokens)
    cost = (
        (uncached / 1_000_000.0) * rates["input"]
        + (decision.cached_input_tokens / 1_000_000.0) * rates["cached_input"]
        + (decision.output_tokens / 1_000_000.0) * rates["output"]
    )
    return round(cost, 8)


@dataclass
class TrialResult:
    """Outcome and unit-economics record for one (task, trial) execution."""

    task_id: str
    category: str
    trial_index: int
    policy_name: str
    passed: bool
    actual_outcome: str
    expected_outcome: str
    failure_category: str
    steps_executed: int
    llm_calls: int
    fast_path_steps: int
    input_tokens: int
    cached_input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_ms: float
    run_id: str | None = None
    span_count: int = 0
    orphan_spans: int = 0


@dataclass
class EvalScorecard:
    """Aggregated Chapter 6 evaluation scorecard across tasks and trials."""

    policy_name: str
    task_count: int
    trials_per_task: int
    total_trials: int
    passed_trials: int
    pass_at_1: float
    pass_pow_k: float
    trial_pass_rate: float
    total_llm_calls: int
    fast_path_steps: int
    total_input_tokens: int
    total_cached_tokens: int
    total_output_tokens: int
    total_cost_usd: float
    cost_per_success_usd: float | None
    p50_latency_ms: float
    p95_latency_ms: float
    avg_steps: float
    failure_taxonomy: dict[str, int] = field(default_factory=dict)
    per_category: dict[str, dict] = field(default_factory=dict)
    trials: list[TrialResult] = field(default_factory=list)


class EvalRunner:
    """Executes an EvalTask list across k trials, emitting optional Chapter 5 runs."""

    def __init__(self, runs_root: Path | None = None, *, record_runs: bool = False):
        self.runs_root = Path(runs_root) if runs_root else None
        self.record_runs = record_runs and self.runs_root is not None

    def run_trial(self, task: EvalTask, policy, *, trial_index: int) -> TrialResult:
        run_id = f"eval_{task.task_id}_t{trial_index}_{uuid4().hex[:6]}" if self.record_runs else None
        store = CheckpointStore(self.runs_root, run_id=run_id) if self.record_runs else None
        tracer = SpanTracer(store.run_dir / "spans.jsonl") if store else None
        memory = DurableWorkingMemory(store.ledger) if store else None

        total_in = 0
        total_cached = 0
        total_out = 0
        total_cost = 0.0
        total_latency = 0.0
        total_llm_calls = 0
        fast_path_steps = 0
        prior_stall = False
        actual_outcome = task.expected_outcome
        failure_category = "none"
        passed = True
        steps_executed = 0

        def _execute_steps():
            nonlocal total_in, total_cached, total_out, total_cost, total_latency
            nonlocal total_llm_calls, fast_path_steps, prior_stall
            nonlocal actual_outcome, failure_category, passed, steps_executed

            for step in task.steps:
                steps_executed += 1
                decision = policy.decide(task, step, trial_index=trial_index, prior_stall=prior_stall)
                step_cost = compute_step_cost_usd(decision)
                total_in += decision.input_tokens
                total_cached += decision.cached_input_tokens
                total_out += decision.output_tokens
                total_cost += step_cost
                total_latency += decision.latency_ms
                total_llm_calls += decision.llm_calls
                if decision.fast_path_used:
                    fast_path_steps += 1

                guard_decision = {"allowed": decision.action != "blocked", "reason": "ok"}
                if decision.action == "blocked":
                    guard_decision["reason"] = "target_not_authorized"

                if step.has_side_effect and step.effect_key and guard_decision["allowed"] and store and memory:
                    if step.effect_key not in store.ledger.effects:
                        memory.begin_effect(
                            step.effect_key,
                            step=step.step_index,
                            meta={"task_id": task.task_id},
                        )

                verdict = step.verify_verdict if decision.succeeded else "failed"
                if not decision.succeeded:
                    passed = False
                    actual_outcome = "failed"
                    failure_category = decision.failure_category or step.failure_category_if_missed
                else:
                    actual_outcome = verdict

                if tracer:
                    with tracer.span(
                        "agent.turn",
                        attributes={
                            "eval.task_id": task.task_id,
                            "eval.category": task.category,
                            "step.number": step.step_index,
                            "model.tier": decision.model_tier,
                            "router.escalation_reason": decision.escalation_reason or "",
                            "fast_path.used": decision.fast_path_used,
                        },
                    ):
                        with tracer.span(
                            "gen_ai.chat",
                            attributes={
                                "gen_ai.request.model": decision.model_tier,
                                "gen_ai.usage.input_tokens": decision.input_tokens,
                                "gen_ai.usage.cached_input_tokens": decision.cached_input_tokens,
                                "gen_ai.usage.output_tokens": decision.output_tokens,
                                "gen_ai.usage.cost_usd": step_cost,
                            },
                        ):
                            pass
                        with tracer.span(
                            "browser.act",
                            attributes={"action": decision.action, "target_id": decision.target_id},
                        ) as act_span:
                            if not decision.succeeded:
                                act_span.mark_error("EvalStepFailure", f"Failed with {failure_category}")

                if store and memory:
                    memory.notes.append(f"step {step.step_index}: {decision.action}({decision.target_id}) -> {verdict}")
                    page_stub = _EvalPageStub(BASE_URL + step.url_path)
                    store.save_turn(
                        step.step_index,
                        page_stub,
                        goal=task.goal,
                        index_text=step.index_text,
                        state_hash=step.state_hash,
                        plan={"action": decision.action, "target_id": decision.target_id},
                        guard_decision=guard_decision,
                        verify_verdict=verdict,
                        verify_evidence=dict(step.verify_evidence),
                        memory=memory,
                        model_meta={
                            "tier": decision.model_tier,
                            "input_tokens": decision.input_tokens,
                            "cached_input_tokens": decision.cached_input_tokens,
                            "output_tokens": decision.output_tokens,
                            "cost_usd": step_cost,
                            "fast_path": decision.fast_path_used,
                        },
                    )
                    if step.has_side_effect and step.effect_key and guard_decision["allowed"] and decision.succeeded:
                        memory.finish_effect(
                            step.effect_key,
                            verdict,
                            step=step.step_index,
                            meta={"task_id": task.task_id},
                        )

                prior_stall = step.is_stall_turn
                if not decision.succeeded:
                    break

        if tracer:
            with tracer.span("agent.run", attributes={"eval.task_id": task.task_id, "eval.policy": policy.name}):
                _execute_steps()
        else:
            _execute_steps()

        if passed and actual_outcome != task.expected_outcome:
            passed = False
            failure_category = "planning"

        span_count = 0
        orphan_spans = 0
        if store:
            spans = load_spans(store.run_dir / "spans.jsonl")
            summary = summarize_spans(spans)
            span_count = summary["span_count"]
            orphan_spans = summary["orphan_count"]

        return TrialResult(
            task_id=task.task_id,
            category=task.category,
            trial_index=trial_index,
            policy_name=policy.name,
            passed=passed,
            actual_outcome=actual_outcome,
            expected_outcome=task.expected_outcome,
            failure_category=failure_category,
            steps_executed=steps_executed,
            llm_calls=total_llm_calls,
            fast_path_steps=fast_path_steps,
            input_tokens=total_in,
            cached_input_tokens=total_cached,
            output_tokens=total_out,
            cost_usd=round(total_cost, 6),
            latency_ms=round(total_latency, 3),
            run_id=run_id,
            span_count=span_count,
            orphan_spans=orphan_spans,
        )

    def run_suite(self, tasks: list[EvalTask], policy, *, trials: int = 3) -> EvalScorecard:
        results: list[TrialResult] = []
        for task in tasks:
            for trial_idx in range(1, trials + 1):
                results.append(self.run_trial(task, policy, trial_index=trial_idx))
        return aggregate_scorecard(policy.name, tasks, results, trials=trials)


def aggregate_scorecard(
    policy_name: str,
    tasks: list[EvalTask],
    results: list[TrialResult],
    *,
    trials: int,
) -> EvalScorecard:
    """Compute pass@1, pass^k, failure taxonomy, latency percentiles, and cost/success."""
    by_task: dict[str, list[TrialResult]] = {}
    for row in results:
        by_task.setdefault(row.task_id, []).append(row)

    pass_at_1_count = sum(1 for t in tasks if by_task[t.task_id][0].passed)
    pass_pow_k_count = sum(1 for t in tasks if all(r.passed for r in by_task[t.task_id]))
    passed_trials = sum(1 for r in results if r.passed)
    total_cost = round(sum(r.cost_usd for r in results), 6)
    latencies = sorted(r.latency_ms for r in results)
    p50 = round(statistics.median(latencies), 3) if latencies else 0.0
    p95_idx = min(len(latencies) - 1, max(0, int(len(latencies) * 0.95) - 1)) if latencies else 0
    p95 = round(latencies[p95_idx], 3) if latencies else 0.0

    taxonomy: dict[str, int] = {}
    for row in results:
        if not row.passed:
            taxonomy[row.failure_category] = taxonomy.get(row.failure_category, 0) + 1

    per_category: dict[str, dict] = {}
    for cat in CATEGORIES:
        cat_tasks = [t for t in tasks if t.category == cat]
        if not cat_tasks:
            continue
        cat_rows = [r for r in results if r.category == cat]
        cat_passed = sum(1 for r in cat_rows if r.passed)
        cat_cost = round(sum(r.cost_usd for r in cat_rows), 6)
        per_category[cat] = {
            "tasks": len(cat_tasks),
            "pass_at_1": round(sum(1 for t in cat_tasks if by_task[t.task_id][0].passed) / len(cat_tasks), 4),
            "pass_pow_k": round(sum(1 for t in cat_tasks if all(r.passed for r in by_task[t.task_id])) / len(cat_tasks), 4),
            "passed_trials": cat_passed,
            "total_trials": len(cat_rows),
            "cost_per_success_usd": round(cat_cost / cat_passed, 6) if cat_passed else None,
        }

    return EvalScorecard(
        policy_name=policy_name,
        task_count=len(tasks),
        trials_per_task=trials,
        total_trials=len(results),
        passed_trials=passed_trials,
        pass_at_1=round(pass_at_1_count / len(tasks), 4) if tasks else 0.0,
        pass_pow_k=round(pass_pow_k_count / len(tasks), 4) if tasks else 0.0,
        trial_pass_rate=round(passed_trials / len(results), 4) if results else 0.0,
        total_llm_calls=sum(r.llm_calls for r in results),
        fast_path_steps=sum(r.fast_path_steps for r in results),
        total_input_tokens=sum(r.input_tokens for r in results),
        total_cached_tokens=sum(r.cached_input_tokens for r in results),
        total_output_tokens=sum(r.output_tokens for r in results),
        total_cost_usd=total_cost,
        cost_per_success_usd=round(total_cost / passed_trials, 6) if passed_trials else None,
        p50_latency_ms=p50,
        p95_latency_ms=p95,
        avg_steps=round(sum(r.steps_executed for r in results) / len(results), 2) if results else 0.0,
        failure_taxonomy=taxonomy,
        per_category=per_category,
        trials=results,
    )


def save_scorecard(scorecard: EvalScorecard, json_path: Path, csv_path: Path | None = None):
    """Write structured JSON scorecard and optional per-trial CSV."""
    json_path.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(scorecard)
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    if csv_path:
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        fieldnames = list(asdict(scorecard.trials[0]).keys()) if scorecard.trials else []
        with csv_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            for trial in scorecard.trials:
                writer.writerow(asdict(trial))
