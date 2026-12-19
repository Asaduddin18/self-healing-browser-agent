"""Live Session Takeover & Resume via Chrome DevTools Protocol (CDP)."""

from dataclasses import asdict, dataclass
from threading import Event, Lock

from .checkpoint import CheckpointStore
from .ledger import DurableWorkingMemory

PAUSE_REASONS = {"auth_or_2fa", "captcha", "high_impact_approval", "inconclusive_write"}


@dataclass
class TakeoverRequest:
    run_id: str
    step_number: int
    reason: str
    goal: str
    url: str
    pending_effects: dict
    blocker_detail: str


class CDPTakeoverSession:
    """Streams headless frames via Page.startScreencast and dispatches human input via CDP."""

    def __init__(self, page, cdp_session=None):
        self.page = page
        self.cdp = cdp_session if cdp_session is not None else page.context.new_cdp_session(page)
        self.latest_frame_b64: str | None = None
        self.active = False

    def _on_frame(self, params: dict):
        self.latest_frame_b64 = params.get("data")
        session_id = params.get("sessionId")
        if session_id is not None:
            self.cdp.send("Page.screencastFrameAck", {"sessionId": session_id})

    def start(self, *, quality: int = 70):
        if hasattr(self.cdp, "on"):
            self.cdp.on("Page.screencastFrame", self._on_frame)
        self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": quality})
        self.active = True

    def dispatch_click(self, x: float, y: float):
        self.cdp.send("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1})
        self.cdp.send("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1})

    def dispatch_text(self, text: str):
        self.cdp.send("Input.insertText", {"text": text})

    def dispatch_key(self, key: str):
        self.cdp.send("Input.dispatchKeyEvent", {"type": "keyDown", "key": key})
        self.cdp.send("Input.dispatchKeyEvent", {"type": "keyUp", "key": key})

    def stop(self):
        if not self.active:
            return
        try:
            self.cdp.send("Page.stopScreencast", {})
        finally:
            self.active = False
            if hasattr(self.cdp, "detach"):
                self.cdp.detach()


class TakeoverGate:
    """Coordinates PAUSE_FOR_HUMAN state between the browser loop and the Trace Viewer UI."""

    def __init__(self):
        self._lock = Lock()
        self._resumed = Event()
        self.request: TakeoverRequest | None = None
        self.session: CDPTakeoverSession | None = None
        self.human_note: str = ""

    def pause(self, request: TakeoverRequest, session: CDPTakeoverSession):
        if request.reason not in PAUSE_REASONS:
            raise ValueError(f"Unsupported pause reason: {request.reason}")
        with self._lock:
            self.request = request
            self.session = session
            self.human_note = ""
            self._resumed.clear()
        session.start()

    def status(self) -> dict:
        with self._lock:
            if self.request is None or self.session is None:
                return {"paused": False}
            return {
                "paused": True,
                "request": asdict(self.request),
                "frame_b64": self.session.latest_frame_b64,
            }

    def handle_input(self, payload: dict) -> dict:
        with self._lock:
            if self.session is None or not self.session.active:
                raise RuntimeError("No active takeover session")
            kind = payload.get("kind")
            if kind == "click":
                self.session.dispatch_click(float(payload["x"]), float(payload["y"]))
            elif kind == "text":
                self.session.dispatch_text(str(payload["text"]))
            elif kind == "key":
                self.session.dispatch_key(str(payload["key"]))
            else:
                raise ValueError(f"Unknown input kind: {kind}")
            return {"ok": True, "kind": kind}

    def complete_resume(self, note: str = "") -> dict:
        with self._lock:
            self.human_note = note
            self._resumed.set()
            return {"resumed": True, "note": note}

    def finish_and_checkpoint(
        self,
        store: CheckpointStore,
        memory: DurableWorkingMemory,
        *,
        step_number: int,
        index_text: str,
        state_hash: str,
        reconcile_effect_id: str | None = None,
        reconcile_outcome: str | None = None,
    ) -> dict:
        """Stop screencast, persist updated storage_state + ledger, and return resume checkpoint."""
        with self._lock:
            session = self.session
            request = self.request
            note = self.human_note
            self.session = None
            self.request = None
        if session is None or request is None:
            raise RuntimeError("No takeover session to finish")
        session.stop()
        if reconcile_effect_id and reconcile_outcome:
            memory.finish_effect(reconcile_effect_id, reconcile_outcome, step=step_number, meta={"source": "human_takeover"})
        memory.notes.append(f"Step {step_number}: human takeover resolved ({request.reason}) {note}".strip())
        return store.save_turn(
            step_number,
            session.page,
            goal=request.goal,
            index_text=index_text,
            state_hash=state_hash,
            plan={"action": "human_takeover", "reason": request.reason},
            guard_decision={"authorization": "human_approved"},
            verify_verdict="confirmed",
            verify_evidence={"human_note": note, "reason": request.reason},
            memory=memory,
        )
