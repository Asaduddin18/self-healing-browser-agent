"""Tiered fast-vs-reasoning model router driven by browser-agent runtime signals."""

from dataclasses import dataclass

from chapter1.testbed import BASE_URL

from .eval_runner import PolicyDecision
from .prompt_cache import PrefixCacheAuditor, PromptAssembler
from .suite import EvalTask, StepSpec


@dataclass(frozen=True)
class RouteDecision:
    """Routing outcome for a single browser-agent turn."""

    tier: str
    reason: str


class ModelRouter:
    """Routes clean turns to the fast tier and escalates hard turns to reasoning."""

    def __init__(self, *, ambiguity_threshold: float = 0.35):
        self.ambiguity_threshold = ambiguity_threshold

    def route(self, task: EvalTask, step: StepSpec, *, prior_stall: bool) -> RouteDecision:
        if prior_stall:
            return RouteDecision(tier="reasoning", reason="stall_recovery")
        if step.requires_vision:
            return RouteDecision(tier="reasoning", reason="vision_fallback")
        if step.ambiguity_score >= self.ambiguity_threshold:
            return RouteDecision(tier="reasoning", reason="ambiguous_candidates")
        return RouteDecision(tier="fast", reason="default_fast")


class _TieredBasePolicy:
    """Shared execution logic for all-fast, all-reasoning, and routed policies."""

    name = "tiered_base"

    def __init__(self, *, assembler: PromptAssembler | None = None):
        self.assembler = assembler or PromptAssembler()
        # Separate KV-cache auditors per tier because fast and reasoning models have distinct caches.
        self._auditors = {
            "fast": PrefixCacheAuditor(),
            "reasoning": PrefixCacheAuditor(),
        }
        self._turn_counts = {"fast": 0, "reasoning": 0}
        self.escalation_counts: dict[str, int] = {}

    def select_route(self, task: EvalTask, step: StepSpec, *, prior_stall: bool) -> RouteDecision:
        raise NotImplementedError

    def decide(self, task: EvalTask, step: StepSpec, *, trial_index: int, prior_stall: bool) -> PolicyDecision:
        route = self.select_route(task, step, prior_stall=prior_stall)
        self._turn_counts[route.tier] += 1
        self.escalation_counts[route.reason] = self.escalation_counts.get(route.reason, 0) + 1

        layout = self.assembler.build_stable(
            goal=task.goal,
            site_rules=f"Category: {task.category}; Expected outcome: {task.expected_outcome}",
            turn=step.step_index,
            url=BASE_URL + step.url_path,
            index_text=step.index_text,
            memory_summary=f"prior_stall={prior_stall}, trial={trial_index}",
        )
        audit = self._auditors[route.tier].observe(layout, turn_index=self._turn_counts[route.tier])
        total_tokens = max(audit.total_tokens, step.base_input_tokens)
        cached_tokens = min(audit.cached_tokens, total_tokens)

        # Fast tier is ~3x faster than reasoning, but fails steps that genuinely need reasoning or vision.
        if route.tier == "fast":
            succeeded = not (step.requires_reasoning or step.requires_vision)
            failure_cat = "none" if succeeded else step.failure_category_if_missed
            latency_ms = round(step.base_latency_ms * (0.28 if cached_tokens > 0 else 0.34), 3)
            out_tokens = max(24, int(step.base_output_tokens * 0.7))
        else:
            succeeded = True
            failure_cat = "none"
            latency_ms = round(step.base_latency_ms * (0.85 if cached_tokens > 0 else 1.0), 3)
            out_tokens = step.base_output_tokens

        return PolicyDecision(
            action=step.expected_action,
            target_id=step.target_id,
            model_tier=route.tier,
            input_tokens=total_tokens,
            cached_input_tokens=cached_tokens,
            output_tokens=out_tokens,
            latency_ms=latency_ms,
            llm_calls=1,
            cache_hit=cached_tokens > 0,
            escalation_reason=None if route.tier == "fast" else route.reason,
            succeeded=succeeded,
            failure_category=failure_cat,
        )

    @property
    def fast_turn_share(self) -> float:
        total = self._turn_counts["fast"] + self._turn_counts["reasoning"]
        return round(self._turn_counts["fast"] / total, 4) if total else 0.0


class AllFastPolicy(_TieredBasePolicy):
    """Routes every turn to the fast tier (demonstrates quality drop on hard turns)."""

    name = "all_fast"

    def select_route(self, task: EvalTask, step: StepSpec, *, prior_stall: bool) -> RouteDecision:
        return RouteDecision(tier="fast", reason="forced_fast")


class AllReasoningPolicy(_TieredBasePolicy):
    """Routes every turn to the reasoning tier with prefix caching."""

    name = "all_reasoning_cached"

    def select_route(self, task: EvalTask, step: StepSpec, *, prior_stall: bool) -> RouteDecision:
        return RouteDecision(tier="reasoning", reason="forced_reasoning")


class RoutedHybridPolicy(_TieredBasePolicy):
    """Defaults to fast tier and escalates to reasoning only on explicit runtime signals."""

    name = "routed_hybrid_cached"

    def __init__(self, *, router: ModelRouter | None = None, assembler: PromptAssembler | None = None):
        super().__init__(assembler=assembler)
        self.router = router or ModelRouter()

    def select_route(self, task: EvalTask, step: StepSpec, *, prior_stall: bool) -> RouteDecision:
        return self.router.route(task, step, prior_stall=prior_stall)
