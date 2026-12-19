"""Milestone 1 acceptance check: turn checkpoints + crash-safe durable ledger."""

import os
from contextlib import ExitStack
from pathlib import Path
from threading import Thread

from playwright.sync_api import sync_playwright

from runtime.metrics import trace_step
from runtime.runner import STARTUP_TIMEOUT_MS, open_allowed, origin
from runtime.testbed import BASE_URL, LabServer, new_context
from perception.indexer import Indexer
from recovery.memory import DuplicateEffect
from recovery.stall import state_hash

from .checkpoint import CheckpointStore
from .ledger import DurableWorkingMemory

ROOT = Path(__file__).resolve().parents[1]
REQUIRED_ARTIFACTS = ("checkpoint.json", "storage_state.json", "index.txt", "screenshot.png", "working_memory.json")


def main():
    trace = Path(os.environ.get("TRACE_PATH", ROOT / "outputs" / "observability-checkpoint.jsonl"))
    runs_root = ROOT / "outputs" / "runs"

    with ExitStack() as stack:
        server = stack.enter_context(LabServer())
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        stack.callback(thread.join)
        stack.callback(server.shutdown)

        playwright = stack.enter_context(sync_playwright())
        browser = playwright.chromium.launch(timeout=STARTUP_TIMEOUT_MS)
        stack.callback(browser.close)

        # Phase A: Run two turns and simulate a crash right after Pay is dispatched.
        store = CheckpointStore(runs_root)
        run_id = store.run_id
        memory = DurableWorkingMemory(store.ledger)

        with ExitStack() as session_stack:
            page = new_context(session_stack, browser).new_page()
            response = open_allowed(page, BASE_URL + "/", {origin(BASE_URL)})
            if response is None or not response.ok:
                raise RuntimeError("Could not open local testbed")

            with Indexer(page) as indexer:
                # Turn 1: Save preferences (cookie + localStorage) and checkpoint.
                with trace_step(trace, "checkpoint_turn_1", page.url, "save preferences and checkpoint") as row:
                    page.get_by_role("button", name="Save preferences").click()
                    snap1 = indexer.capture()
                    memory.notes.append("Turn 1: saved user preferences")
                    cp1 = store.save_turn(
                        1, page,
                        goal="Complete practice payment safely.",
                        index_text=snap1.text,
                        state_hash=state_hash(page.url, snap1.text),
                        plan={"action": "click", "target": "Save preferences"},
                        guard_decision={"authorization": "allowed"},
                        verify_verdict="confirmed",
                        memory=memory,
                    )
                    row.update(run_id=run_id, step_number=1, artifacts=list(cp1["artifacts"]))

                # Turn 2: Prepare Pay, record pending on disk, dispatch Pay, then simulate crash.
                with trace_step(trace, "checkpoint_turn_2_crash", page.url, "dispatch Pay and simulate crash") as row:
                    page.get_by_role("button", name="Finish loading").click()
                    snap2 = indexer.capture()
                    memory.begin_effect("pay:practice-order", step=2)
                    with page.expect_response(
                        lambda r: r.url == BASE_URL + "/pay" and r.request.method == "POST"
                    ) as resp:
                        page.get_by_role("button", name="Pay", exact=True).click()
                    http_status = resp.value.status
                    memory.notes.append("Turn 2: Pay clicked, process crashed before confirmation")
                    cp2 = store.save_turn(
                        2, page,
                        goal="Complete practice payment safely.",
                        index_text=snap2.text,
                        state_hash=state_hash(page.url, snap2.text),
                        plan={"action": "click", "target": "Pay"},
                        guard_decision={"authorization": "allowed", "effect_id": "pay:practice-order"},
                        verify_verdict="inconclusive",
                        verify_evidence={"http_status": http_status, "simulated_crash": True},
                        memory=memory,
                    )
                    row.update(run_id=run_id, step_number=2, http_status=http_status, server_attempts=server.attempts())

        # Simulate process crash: drop in-memory store and memory completely.
        del store, memory

        # Phase B: Restart from disk and verify artifacts + duplicate-Pay protection.
        with trace_step(trace, "checkpoint_restart_verify", BASE_URL + "/", "reload run and block duplicate Pay") as row:
            reloaded_store = CheckpointStore(runs_root, run_id=run_id)
            turns = reloaded_store.list_turns()
            if turns != [1, 2]:
                raise AssertionError(f"Expected turns [1, 2], found {turns}")

            for step_num in turns:
                step_dir = reloaded_store.step_dir(step_num)
                missing = [name for name in REQUIRED_ARTIFACTS if not (step_dir / name).exists()]
                if missing:
                    raise AssertionError(f"Turn {step_num} missing artifacts: {missing}")

            loaded_cp2 = reloaded_store.load_turn(2)
            reloaded_memory = DurableWorkingMemory.from_dict(loaded_cp2["working_memory"], reloaded_store.ledger)
            if reloaded_memory.effects.get("pay:practice-order") != ["pending"]:
                raise AssertionError(f"Expected pending effect on reload, got {reloaded_memory.effects}")

            blocked_duplicate = False
            try:
                reloaded_memory.begin_effect("pay:practice-order", step=3)
            except DuplicateEffect:
                blocked_duplicate = True

            if not blocked_duplicate or server.attempts() != 1:
                raise AssertionError(
                    f"Duplicate effect protection failed: blocked={blocked_duplicate}, attempts={server.attempts()}"
                )

            row.update(
                run_id=run_id,
                reloaded_turns=turns,
                reloaded_effects=reloaded_memory.effects,
                blocked_duplicate=blocked_duplicate,
                server_attempts=server.attempts(),
            )
            print(
                f"Milestone 1 PASS | run_id={run_id} | turns={turns} | "
                f"reloaded_effects={reloaded_memory.effects} | blocked_duplicate={blocked_duplicate} | "
                f"server_attempts={server.attempts()}"
            )


if __name__ == "__main__":
    main()
