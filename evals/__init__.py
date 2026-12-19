"""Evaluation engine, unit economics, deterministic fast-paths, and architecture benchmarks."""

from .bitter_lesson import PurePixelCUAPolicy, run_bitter_lesson_benchmark, write_benchmark_csv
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
    "PurePixelCUAPolicy",
    "run_bitter_lesson_benchmark",
    "write_benchmark_csv",
]
