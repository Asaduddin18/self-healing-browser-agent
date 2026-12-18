"""Chapter 6: Evals, Unit Economics, Deterministic Fast-Paths & the Bitter Lesson."""

from .suite import CATEGORIES, MODEL_PRICING_USD_PER_1M, EvalTask, build_suite
from .eval_runner import EvalRunner, EvalScorecard, HybridPolicy, PolicyDecision, TrialResult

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
]
