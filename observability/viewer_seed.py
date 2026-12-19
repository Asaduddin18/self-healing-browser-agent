"""Milestones 4 & 5 acceptance check: Trace Viewer API, bounding-box marks, replay, and run diff."""

import struct
import zlib
from pathlib import Path

from .checkpoint import CheckpointStore
from .ledger import DurableWorkingMemory
from .replay import prepare_branch
from .telemetry import SpanTracer
from .viewer import ViewerAPI

ROOT = Path(__file__).resolve().parents[1]


def _solid_png(width: int = 320, height: int = 180, rgb=(24, 28, 38)) -> bytes:
    """Generate a valid minimal PNG without external dependencies."""
    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


class _StubContext:
    def storage_state(self):
        return {"cookies": [{"name": "lab_session", "value": "viewer-demo"}], "origins": []}


class _StubPage:
    def __init__(self, url: str):
        self.url = url
        self.context = _StubContext()

    def screenshot(self, path: Path, timeout: int = 2000):
        Path(path).write_bytes(_solid_png())


def seed_demo_runs(runs_root: Path) -> tuple[str, str]:
    """Create a parent run (fails at Step 2) and a forked child branch (recovers at Step 2)."""
    page = _StubPage("http://127.0.0.1:8765/")
    parent = CheckpointStore(runs_root)
    mem = DurableWorkingMemory(parent.ledger)
    tracer_a = SpanTracer(parent.run_dir / "spans.jsonl", trace_id=parent.run_id)

    with tracer_a.span("agent.run", attributes={"agent.goal": "Confirm board and submit"}):
        with tracer_a.span("agent.turn", attributes={"agent.step_number": 1}):
            with tracer_a.span("gen_ai.chat", attributes={"gen_ai.usage.input_tokens": 420, "gen_ai.usage.output_tokens": 35}):
                pass
            mem.notes.append("Turn 1: loaded practice board")
            parent.save_turn(
                1, page,
                goal="Confirm board and submit",
                index_text='[1] button "Confirm"\n[2] button "Pay"',
                state_hash="h1",
                plan={"action": "click", "element_id": 1},
                guard_decision={"authorization": "allowed"},
                verify_verdict="confirmed",
                memory=mem,
                mark_map={"1": {"x": 24, "y": 40, "width": 110, "height": 36}, "2": {"x": 160, "y": 40, "width": 90, "height": 36}},
            )
        with tracer_a.span("agent.turn", attributes={"agent.step_number": 2}):
            with tracer_a.span("gen_ai.chat", attributes={"gen_ai.usage.input_tokens": 980, "gen_ai.usage.output_tokens": 64}):
                pass
            parent.save_turn(
                2, page,
                goal="Confirm board and submit",
                index_text='[1] button "Confirm"\n[2] button "Pay"',
                state_hash="h2",
                plan={"action": "click", "element_id": 99},
                guard_decision={"authorization": "blocked", "reason": "expired_or_unknown_visual_id"},
                verify_verdict="failed",
                verify_evidence={"blocked_reason": "expired_or_unknown_visual_id"},
                memory=mem,
                annotated_png=_solid_png(rgb=(42, 32, 24)),
                mark_map={"1": {"x": 24, "y": 40, "width": 110, "height": 36}, "2": {"x": 160, "y": 40, "width": 90, "height": 36}},
            )

    # Fork from Step 1 and succeed at Step 2 with fewer tokens.
    branch = prepare_branch(runs_root, parent.run_id, from_step=1, model_override="deepseek-reasoner")
    tracer_b = SpanTracer(branch.store.run_dir / "spans.jsonl", trace_id=branch.store.run_id)
    with tracer_b.span("agent.run", attributes={"agent.goal": "Confirm board and submit"}):
        branch.store.save_turn(
            1, page,
            goal="Confirm board and submit",
            index_text='[1] button "Confirm"\n[2] button "Pay"',
            state_hash="h1",
            plan={"action": "click", "element_id": 1},
            guard_decision={"authorization": "allowed"},
            verify_verdict="confirmed",
            memory=branch.memory,
            mark_map={"1": {"x": 24, "y": 40, "width": 110, "height": 36}},
        )
        with tracer_b.span("agent.turn", attributes={"agent.step_number": 2}):
            with tracer_b.span("gen_ai.chat", attributes={"gen_ai.usage.input_tokens": 460, "gen_ai.usage.output_tokens": 28}):
                pass
            branch.memory.begin_effect("pay:practice-order", step=2)
            branch.memory.finish_effect("pay:practice-order", "confirmed", step=2)
            branch.store.save_turn(
                2, page,
                goal="Confirm board and submit",
                index_text='[1] button "Confirm"\n[2] button "Pay"',
                state_hash="h2_ok",
                plan={"action": "click", "element_id": 2},
                guard_decision={"authorization": "allowed", "effect_id": "pay:practice-order"},
                verify_verdict="confirmed",
                verify_evidence={"order_id": "LAB-PAY-001"},
                memory=branch.memory,
                mark_map={"1": {"x": 24, "y": 40, "width": 110, "height": 36}, "2": {"x": 160, "y": 40, "width": 90, "height": 36}},
            )
    return parent.run_id, branch.store.run_id


def main():
    runs_root = ROOT / "outputs" / "runs"
    parent_id, branch_id = seed_demo_runs(runs_root)
    api = ViewerAPI(runs_root)

    runs = api.list_runs()
    run_ids = {r["run_id"] for r in runs}
    assert parent_id in run_ids and branch_id in run_ids

    detail = api.get_run(parent_id)
    assert len(detail["turns"]) == 2
    assert detail["turns"][1]["mark_map"]["2"]["width"] == 90
    assert api.get_step_image(parent_id, 2, "screenshot.png").startswith(b"\x89PNG")

    diff = api.diff(parent_id, branch_id)
    assert diff["forked_from_step"] == 1
    assert diff["first_diverging_step"] == 2
    assert diff["verdict_a"] == "failed" and diff["verdict_b"] == "confirmed"
    assert diff["input_token_delta"] == 460 - 1400

    # Verify /api/replay blocks Step 2 of branch (which dispatched Pay) without acknowledgement (409)
    # and allows it with acknowledgement (200).
    status_blocked, body_blocked = api.replay({"run_id": branch_id, "from_step": 2})
    assert status_blocked == 409 and body_blocked["error"] == "remote_side_effect_warning"
    status_ok, body_ok = api.replay({"run_id": branch_id, "from_step": 2, "allow_remote_replay": True})
    assert status_ok == 200 and body_ok["next_step"] == 3

    print(
        f"Milestones 4 & 5 PASS | parent={parent_id[:8]} | branch={branch_id[:8]} | "
        f"first_diverge=step_{diff['first_diverging_step']} | verdict={diff['verdict_a']}->{diff['verdict_b']} | "
        f"input_token_delta={diff['input_token_delta']} | replay_guard_409=True"
    )


if __name__ == "__main__":
    main()
