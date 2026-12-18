"""Deterministic fast-path selector cache with single-step LLM self-healing on UI drift."""

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path

from chapter1.testbed import BASE_URL

from .eval_runner import PolicyDecision
from .router import RoutedHybridPolicy
from .suite import EvalTask, StepSpec


def extract_semantic_locator(index_text: str, target_id: str) -> str:
    """Extract the indexed accessibility-tree line corresponding to target_id."""
    needle = f"[{target_id}]"
    for line in index_text.splitlines():
        stripped = line.strip()
        if stripped.startswith(needle):
            return stripped[len(needle):].strip()
    return f"id:{target_id}"


def fingerprint_step(url_path: str, target_id: str, semantic_locator: str) -> str:
    """Stable hash of (url_path, target_id, semantic_locator) to detect UI drift."""
    payload = f"{url_path}|{target_id}|{semantic_locator}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]


@dataclass
class CachedStepSkill:
    """Verified deterministic browser action cached for zero-LLM repeat execution."""

    origin: str
    workflow_id: str
    step_index: int
    url_path: str
    action: str
    target_id: str
    semantic_locator: str
    state_fingerprint: str
    expected_verdict: str
    hits: int = 0
    heals: int = 0


class FastPathCache:
    """Persistent (origin, workflow_id, step_index) selector cache with drift validation."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else None
        self._skills: dict[str, CachedStepSkill] = {}
        if self.path and self.path.exists():
            self.load()

    @staticmethod
    def _key(origin: str, workflow_id: str, step_index: int) -> str:
        return f"{origin}::{workflow_id}::{step_index}"

    def lookup(self, origin: str, workflow_id: str, step_index: int) -> CachedStepSkill | None:
        return self._skills.get(self._key(origin, workflow_id, step_index))

    def validate(self, skill: CachedStepSkill, step: StepSpec) -> tuple[bool, str]:
        """Return (True, 'match') if cached locator still matches current DOM index."""
        live_locator = extract_semantic_locator(step.index_text, skill.target_id)
        live_fp = fingerprint_step(step.url_path, skill.target_id, live_locator)
        if live_fp != skill.state_fingerprint:
            return False, "ui_drift_locator_mismatch"
        return True, "match"

    def record(
        self,
        origin: str,
        workflow_id: str,
        step: StepSpec,
        decision: PolicyDecision,
        *,
        healed: bool = False,
    ) -> CachedStepSkill | None:
        # Never cache blocked actions so authorization guards always run fresh.
        if not decision.succeeded or decision.action == "blocked":
            return None
        key = self._key(origin, workflow_id, step.step_index)
        existing = self._skills.get(key)
        locator = extract_semantic_locator(step.index_text, decision.target_id)
        fp = fingerprint_step(step.url_path, decision.target_id, locator)
        skill = CachedStepSkill(
            origin=origin,
            workflow_id=workflow_id,
            step_index=step.step_index,
            url_path=step.url_path,
            action=decision.action,
            target_id=decision.target_id,
            semantic_locator=locator,
            state_fingerprint=fp,
            expected_verdict=step.verify_verdict,
            hits=existing.hits if existing else 0,
            heals=(existing.heals + 1) if (existing and healed) else (1 if healed else 0),
        )
        self._skills[key] = skill
        if self.path:
            self.save()
        return skill

    def save(self):
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {k: asdict(v) for k, v in self._skills.items()}
        self.path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def load(self):
        if not self.path or not self.path.exists():
            return
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self._skills = {k: CachedStepSkill(**v) for k, v in raw.items()}

    def __len__(self) -> int:
        return len(self._skills)


class FastPathSelfHealingPolicy:
    """Executes cached workflows at $0 LLM cost and wakes the LLM only on UI drift."""

    name = "hybrid_fast_path_self_healing"

    def __init__(
        self,
        *,
        cache: FastPathCache | None = None,
        fallback_policy: RoutedHybridPolicy | None = None,
        fast_path_latency_ms: float = 18.0,
    ):
        self.cache = cache if cache is not None else FastPathCache()
        self.fallback = fallback_policy or RoutedHybridPolicy()
        self.fast_path_latency_ms = fast_path_latency_ms
        self.fast_path_hits = 0
        self.cold_llm_steps = 0
        self.healed_steps = 0

    def decide(self, task: EvalTask, step: StepSpec, *, trial_index: int, prior_stall: bool) -> PolicyDecision:
        skill = self.cache.lookup(BASE_URL, task.task_id, step.step_index)
        if skill is not None:
            valid, reason = self.cache.validate(skill, step)
            if valid:
                skill.hits += 1
                self.fast_path_hits += 1
                return PolicyDecision(
                    action=skill.action,
                    target_id=skill.target_id,
                    model_tier="fast_path",
                    input_tokens=0,
                    cached_input_tokens=0,
                    output_tokens=0,
                    latency_ms=self.fast_path_latency_ms,
                    llm_calls=0,
                    cache_hit=True,
                    fast_path_used=True,
                    escalation_reason=None,
                    succeeded=True,
                    failure_category="none",
                )

            # UI drift detected: wake LLM for ONLY this drifted step and patch the cache.
            healed_decision = self.fallback.decide(task, step, trial_index=trial_index, prior_stall=True)
            healed_decision.escalation_reason = reason
            self.healed_steps += 1
            self.cache.record(BASE_URL, task.task_id, step, healed_decision, healed=True)
            return healed_decision

        # Cold miss: run routed LLM policy and populate cache upon verified success.
        decision = self.fallback.decide(task, step, trial_index=trial_index, prior_stall=prior_stall)
        self.cold_llm_steps += 1
        self.cache.record(BASE_URL, task.task_id, step, decision, healed=False)
        return decision
