"""Milestone 6 acceptance check: PAUSE_FOR_HUMAN, CDP screencast/input bridge, and safe resume."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from chapter1.testbed import BASE_URL
from chapter4.memory import DuplicateEffect

from .checkpoint import CheckpointStore
from .ledger import DurableWorkingMemory
from .takeover import CDPTakeoverSession, TakeoverGate, TakeoverRequest


class _MockCDP:
    def __init__(self):
        self.calls = []
        self.handlers = {}
        self.detached = False

    def on(self, event, callback):
        self.handlers[event] = callback

    def send(self, method, params):
        self.calls.append((method, params))
        if method == "Page.startScreencast" and "Page.screencastFrame" in self.handlers:
            self.handlers["Page.screencastFrame"]({"data": "ZmFrZV9qcGVnX2ZyYW1l", "sessionId": 7})

    def detach(self):
        self.detached = True


class _MockContext:
    def __init__(self):
        self.cookies = [{"name": "lab_session", "value": "pre_2fa"}]

    def storage_state(self):
        return {"cookies": list(self.cookies), "origins": []}


class _MockPage:
    def __init__(self):
        self.url = BASE_URL + "/2fa"
        self.context = _MockContext()

    def screenshot(self, path: Path, timeout: int = 2000):
        Path(path).write_bytes(b"\x89PNG\r\n\x1a\nMOCK")


def main():
    with TemporaryDirectory() as tmp:
        runs_root = Path(tmp) / "runs"
        store = CheckpointStore(runs_root)
        memory = DurableWorkingMemory(store.ledger)
        page = _MockPage()
        cdp = _MockCDP()
        gate = TakeoverGate()

        # Agent dispatched Pay (pending) and hit a 2FA verification wall.
        memory.begin_effect("pay:practice-order", step=1)
        req = TakeoverRequest(
            run_id=store.run_id,
            step_number=2,
            reason="auth_or_2fa",
            goal="Complete practice payment after 2FA",
            url=page.url,
            pending_effects=memory.effects,
            blocker_detail="2FA code required to confirm order",
        )
        session = CDPTakeoverSession(page, cdp_session=cdp)
        gate.pause(req, session)

        # Viewer polls status and sees live screencast frame + pending effect context.
        status = gate.status()
        assert status["paused"] is True
        assert status["frame_b64"] == "ZmFrZV9qcGVnX2ZyYW1l"
        assert status["request"]["pending_effects"] == {"pay:practice-order": ["pending"]}

        # Human clicks 2FA input, types code, presses Enter, and browser sets verified cookie.
        gate.handle_input({"kind": "click", "x": 120, "y": 80})
        gate.handle_input({"kind": "text", "text": "482910"})
        gate.handle_input({"kind": "key", "key": "Enter"})
        page.context.cookies.append({"name": "2fa_verified", "value": "true"})
        page.url = BASE_URL + "/orders"
        gate.complete_resume("Entered 2FA code and confirmed order")

        # Loop finishes takeover, checkpoints updated storage_state, and reconciles pending effect.
        cp = gate.finish_and_checkpoint(
            store, memory,
            step_number=2,
            index_text='[1] status "Order recorded"',
            state_hash="h_resumed",
            reconcile_effect_id="pay:practice-order",
            reconcile_outcome="confirmed",
        )
        assert cdp.detached is True
        assert gate.status()["paused"] is False
        assert cp["verify_verdict"] == "confirmed"
        saved_state = json.loads((store.step_dir(2) / "storage_state.json").read_text(encoding="utf-8"))
        assert any(c["name"] == "2fa_verified" for c in saved_state["cookies"])

        # Verify resumed memory still blocks duplicate Pay.
        dup_blocked = False
        try:
            memory.begin_effect("pay:practice-order", step=3)
        except DuplicateEffect:
            dup_blocked = True
        assert dup_blocked and memory.effects["pay:practice-order"] == ["pending", "confirmed"]

        methods = [m for m, _ in cdp.calls]
        assert "Page.startScreencast" in methods and "Page.screencastFrameAck" in methods
        assert "Input.dispatchMouseEvent" in methods and "Input.insertText" in methods and "Page.stopScreencast" in methods

        print(
            f"Milestone 6 PASS | cdp_calls={len(cdp.calls)} | frame_received=True | "
            f"cookie_persisted=True | effects={memory.effects} | dup_blocked={dup_blocked}"
        )


if __name__ == "__main__":
    main()
