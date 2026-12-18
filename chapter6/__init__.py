"""Chapter 6: Evals, Unit Economics, Deterministic Fast-Paths & the Bitter Lesson."""

from .eval_runner import EvalRunner, EvalScorecard, HybridPolicy, PolicyDecision, TrialResult
from .fast_path import CachedStepSkill, FastPathCache, FastPathSelfHealingPolicy
from .prompt_cache import PrefixCacheAuditor, PrefixCachedHybridPolicy, PromptAssembler, PromptLayout
from .router import AllFastPolicy, AllReasoningPolicy, ModelRouter, RouteDecision, RoutedHybridPolicy
from .suite import CATEGORIES, MODEL_PRICING_USD_PER_1M, EvalTask, build_suite

__all__ = [
    "CATEGORIES",
    "MODEL_PRICING_USD_PER_1M",
    "EvalTask",
    "build_suite",
    "EvalRunner",
    "EvalScorecard",
    "HybridPolicy",
    "PolicyDecision",
    "TrialResult",
    "PromptAssembler",
    "PromptLayout",
    "PrefixCacheAuditor",
    "PrefixCachedHybridPolicy",
    "ModelRouter",
    "RouteDecision",
    "AllFastPolicy",
    "AllReasoningPolicy",
    "RoutedHybridPolicy",
    "CachedStepSkill",
    "FastPathCache",
    "FastPathSelfHealingPolicy",
]
