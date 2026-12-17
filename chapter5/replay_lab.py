"""Milestone 3 acceptance check: rewind to Step N, block unsafe replay, preserve ledger."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from chapter4.memory import DuplicateEffect

from .checkpoint import CheckpointStore
from .ledger import DurableWorkingMemory
from .replay import RemoteSideEffectWarning, prepare_branch


class _FakeContext:
    def storage_state(self):
        return {"cookies": [{"name": "lab_session", "value": "fixture"}], "origins": []}


class _FakePage:
    def __init__(self, url: str):
        self.url = url
        self.context = _FakeContext()

    def screenshot(self, path: Path, timeout: int = 2000):
        Path(path).write_bytes(b"\x89PNG\r\n\x1a\nFAKE")


def main():
    with TemporaryDirectory() as tmp:
        runs_root = Path(tmp) / "runs"
        parent = CheckpointStore(runs_root)
        memory = DurableWorkingMemory(parent.ledger)
        page = _FakePage("http://127.0.0.1:8765/")

        # Step 1: Safe read/login setup (no remote write yet).
        memory.notes.append("Turn 1: logged in")
        parent.save_turn(
            1, page,
            goal="Complete checkout",
            index_text='[1] button "Pay"',
            state_hash="hash_1",
            plan={"action": "click", "element_id": 1},
            guard_decision={"authorization": "allowed"},
            verify_verdict="confirmed",
            memory=memory,
        )

        # Step 2: Dispatches remote Pay write.
        memory.begin_effect("pay:practice-order", step=2)
        memory.notes.append("Turn 2: clicked Pay")
        parent.save_turn(
            2, page,
            goal="Complete checkout",
            index_text='[1] text "Waiting for confirmation"',
            state_hash="hash_2",
            plan={"action": "click", "element_id": 1},
            guard_decision={"authorization": "allowed", "effect_id": "pay:practice-order"},
            verify_verdict="inconclusive",
            memory=memory,
        )

        # 1. Rewind to Step 1 (before Pay) -> allowed cleanly, skips Step 1.
        safe_branch = prepare_branch(runs_root, parent.run_id, from_step=1, model_override="deepseek-reasoner")
        meta = json.loads(safe_branch.store.meta_path.read_text(encoding="utf-8"))
        assert safe_branch.next_step == 2
        assert meta["parent_run_id"] == parent.run_id and meta["forked_from_step"] == 1

        # 2. Rewind to Step 2 (after Pay) without acknowledgement -> MUST raise RemoteSideEffectWarning.
        warned = False
        try:
            prepare_branch(runs_root, parent.run_id, from_step=2)
        except RemoteSideEffectWarning:
            warned = True
        assert warned, "Expected RemoteSideEffectWarning when replaying past Pay"

        # 3. Rewind to Step 2 WITH acknowledgement -> branch inherits ledger and STILL blocks duplicate Pay.
        ack_branch = prepare_branch(
            runs_root, parent.run_id, from_step=2,
            allow_remote_replay=True,
            prompt_override="strict-v2",
            model_override="deepseek-reasoner",
        )
        blocked_dup = False
        try:
            ack_branch.memory.begin_effect("pay:practice-order", step=3)
        except DuplicateEffect:
            blocked_dup = True
        assert blocked_dup, "Forked branch must still block duplicate Pay"

        print(
            f"Milestone 3 PASS | parent={parent.run_id[:8]} | safe_branch={safe_branch.store.run_id[:8]} "
            f"(next_step={safe_branch.next_step}) | remote_warning_fired={warned} | "
            f"fork_blocked_duplicate_pay={blocked_dup}"
        )


if __name__ == "__main__":
    main()
