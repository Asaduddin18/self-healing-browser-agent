"""Run the fixed five-case local browser regression suite."""

import argparse
import os
from contextlib import ExitStack
from functools import partial
from pathlib import Path
from threading import Thread
from time import perf_counter
from uuid import uuid4

import tiktoken
from playwright.sync_api import expect, sync_playwright

from runtime.capture import CaptureRun
from runtime.metrics import append_record, collect_steps, trace_step
from runtime.runner import STARTUP_TIMEOUT_MS
from runtime.testbed import BASE_URL, LabServer, check_blur, check_overlay, load_fixture, new_context
from perception.check_indexer import ENCODING, prepare_fixture, require_target
from perception.indexer import Indexer
from perception.virtualized_stress import LAB_URL as STRESS_URL, check_stress

from .verification import FIXTURE_URL, PAY, SAVE, run_case
from .aci import click_feedback

ROOT = Path(__file__).resolve().parents[1]
SUITE = "agent_loop-mini-eval-v1"


def blur_and_overlay(page, trace, _encoding, capture, *, diagnose=None):
    load_fixture(page)
    check_blur(page, trace, capture.stepAndCapture)
    check_overlay(page, trace, capture.stepAndCapture, diagnose=diagnose)


def shadow_and_iframe(page, trace, encoding, capture):
    prepare_fixture(page)
    with Indexer(page) as indexer:
        with trace_step(trace, "eval_index", page.url, "index the shadow control and frame editor") as row:
            snapshot = indexer.capture()
            row["tokens"] = len(encoding.encode_ordinary(snapshot.text))
            if snapshot.warnings:
                raise AssertionError(f"Frame inspection warnings: {snapshot.warnings}")
            shadow = require_target(snapshot, "Generate", "shadow-button")
            editor = require_target(snapshot, "Nested editor text", "editor")
            if snapshot.entries[shadow].frame_id == snapshot.entries[editor].frame_id:
                raise AssertionError("The editor should resolve inside its own frame")

        generate = page.locator("#" + snapshot.resolve(shadow)["id"])
        capture.stepAndCapture(page, "eval_shadow_click", "click the indexed shadow button", generate.click)
        expect(page.locator("#shadow-status")).to_have_text("Generated")
        frame = page.frame_locator('iframe[title="Outer"]').frame_locator('iframe[title="Inner"]')
        field = frame.locator("#" + snapshot.resolve(editor)["id"])
        capture.stepAndCapture(page, "eval_iframe_edit", "edit the indexed frame field", lambda: field.fill("Updated in frame"))
        expect(field).to_have_text("Updated in frame")


def virtualized_scroll(page, trace, encoding, capture):
    check_stress(page, trace, encoding, capture=capture, include_widget=False)


def with_page(check, browser, trace, encoding):
    capture = CaptureRun(trace)
    with ExitStack() as stack:
        page = new_context(stack, browser).new_page()
        check(page, trace, encoding, capture)
    if capture.has_capture_errors:
        raise AssertionError("One or more action capture files could not be written")


def verify_payment(browser, trace, encoding, server):
    before = server.attempts()
    run_case(browser, trace, encoding, PAY, PAY.approval, "confirmed")
    if server.attempts() - before != 1:
        raise AssertionError("Expected exactly one recorded payment")


def run_suite(browser, trace, encoding, server, suite_id, *, variant="baseline"):
    blur_check = partial(blur_and_overlay, diagnose=click_feedback) if variant == "aci" else blur_and_overlay
    cases = (
        ("blur_overlay", BASE_URL + "/", partial(with_page, blur_check, browser, trace, encoding)),
        ("shadow_iframe", "about:blank", partial(with_page, shadow_and_iframe, browser, trace, encoding)),
        ("virtualized_scroll", STRESS_URL, partial(with_page, virtualized_scroll, browser, trace, encoding)),
        ("pay_timeout", PAY.approval.url, partial(verify_payment, browser, trace, encoding, server)),
        ("optimistic_ui", FIXTURE_URL, partial(run_case, browser, trace, encoding, SAVE, SAVE.approval, "failed")),
    )
    started = perf_counter()
    results = []
    for name, url, check in cases:
        with collect_steps() as records:
            case_started = perf_counter()
            result = {"step": "mini_eval_case", "suite": SUITE, "suite_id": suite_id, "variant": variant,
                      "action": name, "url": url, "outcome": "pass", "token_encoding": ENCODING,
                      "model_calls": 0}
            try:
                check()
            except Exception as error:
                result.update(outcome="fail", error_type=type(error).__name__, error=str(error))
            result["latency_ms"] = round((perf_counter() - case_started) * 1_000, 3)
        actions = [row for row in records if row.get("kind") == "browser_action"]
        result.update(
            tokens=sum(row["tokens"] for row in records),
            steps=len(actions),
            action_errors=sum(row["outcome"] == "fail" for row in actions),
            verification=next((row["verification"] for row in reversed(records) if row["step"] == "raw_verify"), None),
        )
        append_record(trace, result)
        results.append(result)

    passed = sum(row["outcome"] == "pass" for row in results)
    summary = {
        "step": "mini_eval_summary", "suite": SUITE, "suite_id": suite_id,
        "variant": variant,
        "url": BASE_URL, "action": "five-case scripted regression", "model_calls": 0,
        "passed": passed, "total": len(results), "pass_rate": passed / len(results),
        "tokens": sum(row["tokens"] for row in results), "token_encoding": ENCODING,
        "steps": sum(row["steps"] for row in results),
        "latency_ms": round((perf_counter() - started) * 1_000, 3),
        "outcome": "pass" if passed == len(results) else "fail",
    }
    append_record(trace, summary)
    return summary


def run_variant(browser, trace, encoding, variant):
    suite_id = uuid4().hex
    with ExitStack() as stack:
        with trace_step(trace, "mini_eval_startup", BASE_URL, "start a fresh fixture server") as row:
            row.update(suite=SUITE, suite_id=suite_id, variant=variant)
            server = stack.enter_context(LabServer())
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            stack.callback(thread.join)
            stack.callback(server.shutdown)
        return run_suite(browser, trace, encoding, server, suite_id, variant=variant)


def compare_results(trace, baseline, aci):
    with trace_step(trace, "mini_eval_comparison", BASE_URL, "compare ACI against the same five cases") as row:
        row.update(
            suite=SUITE, baseline_suite_id=baseline["suite_id"], aci_suite_id=aci["suite_id"],
            baseline_pass_rate=baseline["pass_rate"], aci_pass_rate=aci["pass_rate"],
            pass_rate_delta=round(aci["pass_rate"] - baseline["pass_rate"], 6),
            baseline_steps=baseline["steps"], aci_steps=aci["steps"],
            step_delta=aci["steps"] - baseline["steps"],
            suite_latency_delta_ms=round(aci["latency_ms"] - baseline["latency_ms"], 3),
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", action="store_true", help="Run baseline and ACI on the same fixtures")
    args = parser.parse_args()
    trace = Path(os.environ.get("TRACE_PATH", ROOT / "outputs" / "mini-eval.jsonl"))
    encoding = tiktoken.get_encoding(ENCODING)
    with sync_playwright() as playwright:
        with trace_step(trace, "mini_eval_browser", BASE_URL, "launch Chromium"):
            browser = playwright.chromium.launch(timeout=STARTUP_TIMEOUT_MS)
        try:
            results = [run_variant(browser, trace, encoding, "baseline")]
            if args.compare:
                results.append(run_variant(browser, trace, encoding, "aci"))
                compare_results(trace, *results)
        finally:
            browser.close()
    if any(result["outcome"] != "pass" for result in results):
        raise SystemExit("One or more mini-eval cases failed. See the JSONL case records.")


if __name__ == "__main__":
    main()
