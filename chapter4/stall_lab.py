"""Check that the loop detects silent no-op clicks on a controlled local board."""

import os
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from threading import Thread

import tiktoken
from playwright.sync_api import expect, sync_playwright

from chapter1.capture import CaptureRun
from chapter1.metrics import collect_steps, trace_step
from chapter1.runner import STARTUP_TIMEOUT_MS, open_allowed, origin
from chapter1.testbed import BASE_URL, LabServer, new_context
from chapter2.security_lab import LAB_URL
from chapter3.raw_loop import BOARD, run_loop, scripted_choice

ROOT = Path(__file__).resolve().parents[1]
LAB_STEP_LIMIT = 8


def run_case(browser, trace, encoding, *, silent):
    capture = CaptureRun(trace)
    case = "silent_button" if silent else "working_button"
    with ExitStack() as stack, trace_step(trace, "stall_lab_case", LAB_URL, case) as row:
        row["run_id"] = capture.run_id
        page = new_context(stack, browser).new_page()
        response = open_allowed(page, LAB_URL, {origin(BASE_URL)})
        if response is None or not response.ok:
            raise RuntimeError("Could not open the Confirm board")
        if silent:
            # This fixture is known to have no side effects, so retries are safe in this case.
            page.locator("#lab-confirm").evaluate("""button => {
                window.labClickCount = 0;
                button.onclick = () => { window.labClickCount++; };
            }""")
        workflow = replace(BOARD, repeat_inconclusive=silent)
        with collect_steps() as records:
            result = run_loop(page, trace, encoding, scripted_choice, capture,
                              max_steps=LAB_STEP_LIMIT, workflow=workflow)
        attempts = [record for record in records if record.get("kind") == "browser_action"]
        progress = [record for record in records if record["step"] == "raw_progress"]
        row.update(result=result, actions=len(attempts), step_limit=LAB_STEP_LIMIT,
                   unchanged_steps=progress[-1]["unchanged_steps"], model_calls=0)
        if capture.has_capture_errors or any(record["outcome"] != "pass" for record in attempts):
            raise AssertionError("Expected successful click execution and complete capture")
        if silent:
            row["delivered_clicks"] = page.evaluate("window.labClickCount")
            if not (result == "stalled" and len(attempts) == row["delivered_clicks"] == 2
                    and [record["unchanged_steps"] for record in progress] == [1, 2]
                    and progress[-1]["error_type"] == "StallDetected"):
                raise AssertionError("The silent loop should stall after two delivered clicks")
            expect(page.locator("#board-status")).to_have_text("Ready")
        else:
            if result != "confirmed" or len(attempts) != 1:
                raise AssertionError("The working board should confirm after one click")
            expect(page.locator("#board-status")).to_have_text("Confirmed")


def main():
    trace = Path(os.environ.get("TRACE_PATH", ROOT / "outputs" / "stall-lab.jsonl"))
    encoding = tiktoken.get_encoding("o200k_base")
    with ExitStack() as stack:
        with trace_step(trace, "stall_lab_startup", LAB_URL, "start the local board and Chromium"):
            server = stack.enter_context(LabServer())
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            stack.callback(thread.join)
            stack.callback(server.shutdown)
            playwright = stack.enter_context(sync_playwright())
            browser = playwright.chromium.launch(timeout=STARTUP_TIMEOUT_MS)
            stack.callback(browser.close)
        run_case(browser, trace, encoding, silent=True)
        run_case(browser, trace, encoding, silent=False)


if __name__ == "__main__":
    main()
