"""Durable append-only effect ledger that survives process crashes and restarts."""

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from chapter4.memory import DuplicateEffect, WorkingMemory


def _utc_now():
    return datetime.now(timezone.utc).isoformat()


class DurableLedger:
    """Persists pending and completed side effects to disk before dispatch."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.effects: dict[str, list[str]] = {}
        self.records: list[dict] = []
        self._load()

    def _load(self):
        if not self.path.exists():
            return
        for raw_line in self.path.read_text(encoding="utf-8").splitlines():
            if not raw_line.strip():
                continue
            event = json.loads(raw_line)
            self.records.append(event)
            effect_id = event["effect_id"]
            status = event["status"]
            self.effects.setdefault(effect_id, []).append(status)

    def _append(self, event: dict):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n"
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(line)
            handle.flush()
            os.fsync(handle.fileno())
        self.records.append(event)

    def begin_effect(self, effect_id: str, *, step: int | None = None, meta: dict | None = None):
        if effect_id in self.effects:
            raise DuplicateEffect(effect_id)
        event = {"ts": _utc_now(), "effect_id": effect_id, "status": "pending"}
        if step is not None:
            event["step"] = step
        if meta:
            event["meta"] = meta
        self._append(event)
        self.effects[effect_id] = ["pending"]

    def finish_effect(self, effect_id: str, outcome: str, *, step: int | None = None, meta: dict | None = None):
        if effect_id not in self.effects:
            raise KeyError(f"Unknown effect_id: {effect_id}")
        event = {"ts": _utc_now(), "effect_id": effect_id, "status": outcome}
        if step is not None:
            event["step"] = step
        if meta:
            event["meta"] = meta
        self._append(event)
        self.effects[effect_id].append(outcome)

    def effects_up_to(self, step: int) -> list[dict]:
        """Return all pending/dispatched effect records at or before a given step."""
        return [
            record for record in self.records
            if record.get("status") == "pending" and (record.get("step") or 0) <= step
        ]


class DurableWorkingMemory(WorkingMemory):
    """WorkingMemory backed by a DurableLedger so side effects survive restarts."""

    def __init__(self, ledger: DurableLedger, *, note_limit: int = 6):
        super().__init__(note_limit=note_limit)
        self.ledger = ledger
        self.effects = ledger.effects

    def begin_effect(self, effect_id: str, *, step: int | None = None, meta: dict | None = None):
        self.ledger.begin_effect(effect_id, step=step, meta=meta)
        self.effects = self.ledger.effects

    def finish_effect(self, effect_id: str, outcome: str, *, step: int | None = None, meta: dict | None = None):
        self.ledger.finish_effect(effect_id, outcome, step=step, meta=meta)
        self.effects = self.ledger.effects

    def to_dict(self) -> dict:
        return {
            "effects": self.ledger.effects,
            "failures": [list(item) for item in self.failures],
            "blockers": dict(self.blockers),
            "values": {key: list(vals) for key, vals in self.values.items()},
            "tabs": {ref: "closed" if page.is_closed() else "open" for ref, page in self.tabs.items()},
            "recent": list(self.notes),
        }

    @classmethod
    def from_dict(cls, data: dict, ledger: DurableLedger, *, note_limit: int = 6):
        memory = cls(ledger, note_limit=note_limit)
        memory.failures = [tuple(item) for item in data.get("failures", [])]
        memory.blockers = dict(data.get("blockers", {}))
        memory.values = {key: list(vals) for key, vals in data.get("values", {}).items()}
        for note in data.get("recent", []):
            memory.notes.append(note)
        return memory
