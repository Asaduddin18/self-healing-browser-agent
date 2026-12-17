"""Turn-level checkpoint writer and loader for replayable agent runs."""

import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from chapter1.capture import SCREENSHOT_TIMEOUT_MS, write_json

from .ledger import DurableLedger, DurableWorkingMemory


def _utc_now():
    return datetime.now(timezone.utc).isoformat()


class CheckpointStore:
    """Saves and loads self-contained per-turn snapshots on disk."""

    def __init__(self, runs_root: Path, run_id: str | None = None, *, parent_run_id: str | None = None,
                 forked_from_step: int | None = None):
        self.runs_root = Path(runs_root)
        self.run_id = run_id or uuid4().hex
        self.run_dir = self.runs_root / self.run_id
        self.steps_dir = self.run_dir / "steps"
        self.ledger = DurableLedger(self.run_dir / "ledger.jsonl")
        self.meta_path = self.run_dir / "run.json"
        if not self.meta_path.exists():
            self.run_dir.mkdir(parents=True, exist_ok=True)
            meta = {"run_id": self.run_id, "created_at": _utc_now()}
            if parent_run_id:
                meta["parent_run_id"] = parent_run_id
            if forked_from_step is not None:
                meta["forked_from_step"] = forked_from_step
            write_json(self.meta_path, meta)

    def step_dir(self, step_number: int) -> Path:
        return self.steps_dir / f"{step_number:03d}"

    def save_turn(
        self,
        step_number: int,
        page,
        *,
        goal: str,
        index_text: str,
        state_hash: str,
        plan: dict | None,
        guard_decision: dict,
        verify_verdict: str,
        verify_evidence: dict | None = None,
        memory: DurableWorkingMemory,
        annotated_png: bytes | None = None,
        mark_map: dict | None = None,
        model_meta: dict | None = None,
    ) -> dict:
        directory = self.step_dir(step_number)
        directory.mkdir(parents=True, exist_ok=True)
        artifacts = {}

        def record_file(name: str, writer):
            target = directory / name
            try:
                writer(target)
                artifacts[name] = {"path": str(target.relative_to(self.run_dir)), "bytes": target.stat().st_size}
            except Exception as error:
                artifacts[name] = {"error_type": type(error).__name__, "error": str(error)}

        record_file("screenshot.png", lambda path: page.screenshot(path=path, timeout=SCREENSHOT_TIMEOUT_MS))
        record_file("storage_state.json", lambda path: write_json(path, page.context.storage_state()))
        record_file("index.txt", lambda path: path.write_text(index_text, encoding="utf-8"))
        record_file("working_memory.json", lambda path: write_json(path, memory.to_dict()))

        if annotated_png is not None:
            record_file("annotated.png", lambda path: path.write_bytes(annotated_png))
        if mark_map is not None:
            record_file("mark_map.json", lambda path: write_json(path, mark_map))

        checkpoint = {
            "run_id": self.run_id,
            "step_number": step_number,
            "ts": _utc_now(),
            "url": page.url,
            "goal": goal,
            "state_hash": state_hash,
            "plan": plan,
            "guard": guard_decision,
            "verify_verdict": verify_verdict,
            "verify_evidence": verify_evidence or {},
            "model_meta": model_meta or {},
            "artifacts": artifacts,
        }
        write_json(directory / "checkpoint.json", checkpoint)
        return checkpoint

    def list_turns(self) -> list[int]:
        if not self.steps_dir.exists():
            return []
        turns = []
        for entry in sorted(self.steps_dir.iterdir()):
            if entry.is_dir() and entry.name.isdigit() and (entry / "checkpoint.json").exists():
                turns.append(int(entry.name))
        return turns

    def load_turn(self, step_number: int) -> dict:
        directory = self.step_dir(step_number)
        checkpoint = json.loads((directory / "checkpoint.json").read_text(encoding="utf-8"))
        memory_data = json.loads((directory / "working_memory.json").read_text(encoding="utf-8"))
        checkpoint["working_memory"] = memory_data
        checkpoint["storage_state_path"] = directory / "storage_state.json"
        checkpoint["index_text"] = (directory / "index.txt").read_text(encoding="utf-8")
        return checkpoint
