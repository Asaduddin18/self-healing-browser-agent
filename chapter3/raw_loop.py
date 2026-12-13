"""A bounded browser loop on the local Confirm board."""

import argparse
import os
from contextlib import ExitStack, nullcontext
from dataclasses import dataclass
from pathlib import Path
from threading import Thread
from typing import Callable

import tiktoken
from playwright.sync_api import Error, expect, sync_playwright

from chapter1.capture import CaptureRun
from chapter1.metrics import trace_step
from chapter1.runner import STARTUP_TIMEOUT_MS, open_allowed, origin
from chapter1.testbed import BASE_URL, LabServer, new_context
from chapter2.indexer import Indexer
from chapter2.security_lab import LAB_URL, BlockedAction, authorized_target, model_request, request_plan
from chapter4.memory import DuplicateEffect, WorkingMemory
from chapter4.stall import StallDetected, StallDetector, state_hash

ROOT = Path(__file__).resolve().parents[1]
GOAL = "Confirm the practice board."
STEP_LIMIT = 3
VERIFY_TIMEOUT_MS = 750


class ApprovalRequired(BlockedAction):
    pass


@dataclass(frozen=True)
class Workflow:
    goal: str
    authorize: Callable
    watch: Callable
    verify: Callable
    repeat_inconclusive: bool = False
    perception_missing: Callable | None = None
    recover: Callable | None = None
    effect_id: str | None = None


def scripted_choice(snapshot, _body, _row):
    number = next(
        (i for i, entry in snapshot.entries.items() if entry.role == "button" and entry.label == "Confirm"),
        0,
    )
    return {
        "observation": "Practice board",
        "thought": "Use the visible Confirm button if present.",
        "action": "click" if number else "stop",
        "element_id": number,
    }


def verify_board(page):
    if page.url != LAB_URL:
        return "inconclusive", None
    status = page.locator("#board-status")
    try:
        expect(status).to_have_text("Confirmed", timeout=VERIFY_TIMEOUT_MS)
    except (AssertionError, Error):
        try:
            return "inconclusive", status.inner_text(timeout=VERIFY_TIMEOUT_MS)
        except Error:
            return "inconclusive", None
    return ("confirmed", "Confirmed") if page.url == LAB_URL else ("inconclusive", None)


def board_evidence(page, _observed, _capture, _turn, _memory):
    outcome, status = verify_board(page)
    return outcome, {"board_status": status}


BOARD = Workflow(GOAL, authorized_target, lambda _page: nullcontext(None), board_evidence)


def run_loop(page, trace, encoding, choose, capture, *, max_steps=STEP_LIMIT, workflow=BOARD, memory=None):
    if max_steps <= 0:
        raise ValueError("The step limit must be positive")

    def log(stage, action):
        return trace_step(trace, f"raw_{stage}", page.url, action)

    memory = WorkingMemory() if memory is None else memory
    memory.remember_tab("main", page)
    feedback = None
    stall = StallDetector()
    with Indexer(page) as indexer:
        for turn in range(1, max_steps + 1):
            with log("observe", "build the current page index") as row:
                row.update(run_id=capture.run_id, turn=turn)
                snapshot = indexer.capture()
                if snapshot.warnings:
                    raise RuntimeError("The browser could not inspect every frame")
                before_hash = state_hash(page.url, snapshot.text)
                row.update(entries=len(snapshot.entries), state_hash=before_hash)
                missing = workflow.perception_missing is not None and workflow.perception_missing(page, snapshot)
                if missing:
                    row["perception_missing"] = True
            if missing:
                memory.record_failure("perception", "Target missing from the index")
                return workflow.recover(page, "perception", capture) if workflow.recover else "inconclusive"

            with log("decide", "choose one action from this index") as row:
                body = model_request(snapshot.text, "thought_first", goal=workflow.goal, feedback=feedback)
                memory.add_to_request(body)
                row.update(
                    run_id=capture.run_id, turn=turn, token_encoding=encoding.name,
                    tokens=sum(len(encoding.encode_ordinary(msg["content"])) for msg in body["messages"]),
                )
                plan = choose(snapshot, body, row)

            with log("authorize", "check the proposed browser action") as row:
                row.update(run_id=capture.run_id, turn=turn)
                try:
                    target = workflow.authorize(page, snapshot, plan)
                except BlockedAction as error:
                    stall.reset()
                    memory.record_failure("authorization", str(error))
                    row.update(authorization="blocked", reason=str(error))
                    if isinstance(error, ApprovalRequired) or str(error) == "outside_lab":
                        return "blocked"
                    feedback = "The last proposal was blocked without clicking. Use a fresh indexed choice."
                    continue
                row["authorization"] = "allowed" if target is not None else "stop_requested"
                row["element_id"] = plan["element_id"]
            if target is None:
                return "stopped"

            def click_authorized():
                # The capture wrapper may take time before dispatching the click.
                live_target = workflow.authorize(page, snapshot, plan)
                if workflow.effect_id is not None:
                    try:
                        memory.begin_effect(workflow.effect_id)
                    except DuplicateEffect as error:
                        raise BlockedAction("effect_already_attempted") from error
                live_target.click()

            with workflow.watch(page) as observed:
                try:
                    capture.stepAndCapture(page, f"raw_act_{turn}", "click the authorized button", click_authorized)
                    execution = "click_returned"
                except BlockedAction as error:
                    memory.record_failure("authorization", str(error))
                    return "blocked"
                except Error:
                    execution = "browser_error"
                    memory.record_failure("execution", "Browser did not confirm click dispatch")
                else:
                    memory.resolve("execution")
                    memory.resolve("authorization")

                with log("verify", "check whether the requested outcome happened") as row:
                    row.update(run_id=capture.run_id, turn=turn, execution=execution)
                    outcome, evidence = workflow.verify(page, observed, capture, turn, memory)
                    if workflow.effect_id is not None:
                        memory.finish_effect(workflow.effect_id, outcome)
                    if outcome == "confirmed":
                        memory.resolve("execution")
                        memory.resolve("verification")
                    else:
                        memory.record_failure("verification", outcome)
                    memory.notes.append(f"Turn {turn} on {page.url}: {execution}, {outcome}")
                    row.update(evidence, verification=outcome, goal_reached=outcome == "confirmed")

            try:
                with log("progress", "compare the URL and index after the action") as row:
                    row.update(run_id=capture.run_id, turn=turn, before_hash=before_hash, verification=outcome)
                    after = indexer.capture()
                    if after.warnings:
                        raise RuntimeError("The browser could not inspect every frame after the action")
                    after_hash = state_hash(page.url, after.text)
                    row.update(after_hash=after_hash, unchanged_steps=stall.record(before_hash, after_hash))
                    if outcome == "inconclusive" and execution == "click_returned":
                        stall.raise_if_stalled()
            except StallDetected:
                memory.record_failure("progress", "The URL and page index stayed unchanged")
                return workflow.recover(page, "stall", capture) if workflow.recover else "stalled"
            except (Error, RuntimeError):
                memory.record_failure("progress", "Could not inspect the page after the action")
                return outcome  # Missing progress evidence cannot justify another click.
            if outcome != "inconclusive" or execution != "click_returned" or not workflow.repeat_inconclusive:
                return outcome
            feedback = "The last action did not confirm the requested result. Use a fresh indexed choice."
    return "step_limit"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", action="store_true", help="Use DeepSeek instead of the scripted chooser")
    parser.add_argument("--env-file", help="Read DEEPSEEK_API_KEY from a local dotenv file")
    args = parser.parse_args()
    api_key = os.environ.get("DEEPSEEK_API_KEY") if args.model else None
    if args.model and not api_key and args.env_file:
        from dotenv import dotenv_values

        api_key = dotenv_values(args.env_file).get("DEEPSEEK_API_KEY")
    if args.model and not api_key:
        parser.error("--model requires DEEPSEEK_API_KEY")

    trace = Path(os.environ.get("TRACE_PATH", ROOT / "outputs" / "chapter1.jsonl"))
    encoding = tiktoken.get_encoding("o200k_base")
    capture = CaptureRun(trace)

    def choose(snapshot, body, row):
        row["mode"] = "deepseek" if args.model else "scripted"
        return request_plan(api_key, body, row) if args.model else scripted_choice(snapshot, body, row)

    with ExitStack() as stack:
        with trace_step(trace, "raw_startup", LAB_URL, "open the Confirm board") as row:
            row["run_id"] = capture.run_id
            server = stack.enter_context(LabServer())
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            stack.callback(thread.join)
            stack.callback(server.shutdown)
            playwright = stack.enter_context(sync_playwright())
            browser = playwright.chromium.launch(timeout=STARTUP_TIMEOUT_MS)
            stack.callback(browser.close)
            page = new_context(stack, browser).new_page()
            response = open_allowed(page, LAB_URL, {origin(BASE_URL)})
            if response is None or not response.ok:
                raise RuntimeError("Could not open the Confirm board")
        outcome = run_loop(page, trace, encoding, choose, capture)
        with trace_step(trace, "raw_result", page.url, "record the verified goal outcome") as row:
            row.update(run_id=capture.run_id, goal_outcome=outcome, capture_errors=capture.has_capture_errors)
    if outcome != "confirmed" or capture.has_capture_errors:
        raise SystemExit(f"Goal={outcome}; capture_errors={capture.has_capture_errors}")


if __name__ == "__main__":
    main()
