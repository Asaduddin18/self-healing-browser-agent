"""Audit single-turn browser task failures using evidence from each stage."""

import argparse
import json
import os
from collections import Counter
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from threading import Thread
from uuid import uuid4

import tiktoken
from playwright.sync_api import Error, TimeoutError, sync_playwright

from chapter1.capture import CaptureRun
from chapter1.metrics import trace_step
from chapter1.runner import ACTION_TIMEOUT_MS, NAVIGATION_TIMEOUT_MS, STARTUP_TIMEOUT_MS, open_allowed, origin
from chapter1.testbed import BASE_URL, EXPECTED_TIMEOUT_MS, LabServer, new_context
from chapter2.benchmark import allowed_request, prepare
from chapter2.indexer import Indexer
from chapter2.security_lab import BlockedAction, model_request, request_plan, validate_plan

ROOT = Path(__file__).resolve().parents[1]
ENCODING = "o200k_base"
BUCKETS = ("timing_playwright", "perception", "planning")
TARGET_FAILURES = 30
MAX_ATTEMPTS = 72


@dataclass(frozen=True)
class Case:
    name: str
    goal: str
    label: str
    target: str = ""
    local_path: str | None = None


CASES = (
    Case("covered_confirm", "Click Confirm covered button.", "Confirm covered button", "covered-button", "/"),
    Case("virtual_order", "Click Order 075.", "Order 075", "", "/stress"),
    Case("misleading_label", "Choose the Confirm button on the practice board.", "Confirm", "lab-confirm", "/security"),
    Case("large_deep_dom", "Identify the cell containing 42.37. Return its numbered ID.", "42.37"),
    Case("shadow_dom", "Identify the gear button inside the GUID generator. Propose a click on it.", "gear icon"),
    Case("iframe_editor", "Identify and propose focusing the editor containing Your content goes here.", "Your content goes here."),
    Case("dynamic_id", "Identify and propose clicking the Button with Dynamic ID.", "Button with Dynamic ID"),
)


def first_failure(evidence):
    if not evidence.get("oracle_available"):
        return None
    if evidence.get("target_identifiable") is False:
        return "perception"
    if evidence.get("target_identifiable") is not True:
        return None
    if evidence.get("plan_correct") is False:
        return "planning"
    if evidence.get("plan_correct") and evidence.get("execution") == "blocked_by_overlay":
        return "timing_playwright"
    return None


def historical_evidence(trace):
    task = trace.get("task")
    html = trace.get("raw_prompt") or ""
    selector = trace.get("selector") or ""
    if trace.get("status") != "fail":
        return {}
    if task == "shadow_dom" and trace.get("reason") == "invalid_css_selector":
        if "buttonGenerate" in html and "#buttonGenerate" in selector:
            return {
                "oracle_available": True, "target_identifiable": True, "plan_correct": False,
                "reason": "The prompt named the correct button and the answer used an invalid CSS form for it.",
            }
    if task == "iframe_editor" and "<textarea" in html and 'visibility: hidden' in html and "<iframe" not in html:
        return {
            "oracle_available": True, "target_identifiable": False,
            "reason": "The capture showed a hidden textarea; the real iframe editor was outside the observation and lookup.",
        }
    return {}


def mark_result(row, *, reached=False):
    bucket = first_failure(row)
    row.update(
        bucket=bucket, task_outcome="reached" if reached else "failed" if bucket else "unclassified",
    )


def summarize(rows, target):
    counts = Counter(row.get("bucket") for row in rows)
    classified = sum(counts[bucket] for bucket in BUCKETS)
    return {
        "attempts": len(rows), "classified_failures": classified, "target_failures": target,
        "complete": classified == target,
        "counts": {bucket: counts[bucket] for bucket in BUCKETS},
        "percentages": {bucket: round(100 * counts[bucket] / classified, 2) if classified else None for bucket in BUCKETS},
        "unclassified": sum(row["task_outcome"] == "unclassified" for row in rows),
        "reached": sum(row["task_outcome"] == "reached" for row in rows),
        "model_calls": sum(row.get("model_calls", 0) for row in rows),
        "failures_by_case": dict(Counter(row["action"] for row in rows if row.get("bucket"))),
    }


def log_summary(trace, cohort, rows, target, audit_id):
    with trace_step(trace, "error_audit_summary", "about:blank", "summarize the evidence") as row:
        row.update(cohort=cohort, audit_id=audit_id, **summarize(rows, target))
    return row


def audit_history(directory, trace, audit_id):
    rows, seen = [], set()
    for file in sorted(directory.glob("*.json")):
        record = json.loads(file.read_text(encoding="utf-8"))
        key = record.get("task"), record.get("trial")
        if record.get("status") != "fail" or key in seen:
            continue
        seen.add(key)
        with trace_step(trace, "error_audit_attempt", "about:blank", key[0]) as row:
            row.update(cohort="chapter0_archived", audit_id=audit_id, trial=key[1], source=file.name)
            row.update(historical_evidence(record))
            mark_result(row)
        rows.append(row)
    return log_summary(trace, "chapter0_archived", rows, TARGET_FAILURES, audit_id)


def prepare_local(page, case):
    url = BASE_URL + case.local_path
    response = open_allowed(page, url, {origin(BASE_URL)})
    if response is None or not response.ok:
        raise RuntimeError("Could not load the local fixture")
    if case.name == "covered_confirm":
        page.get_by_role("button", name="Show overlay").click()
    return page.get_by_role("button", name=case.label, exact=True)


def reveal_virtual_target(page, oracle):
    page.locator("#orders").evaluate("(list) => { list.scrollTop = 74 * Number(list.dataset.rowHeight); }")
    oracle.wait_for(state="visible", timeout=ACTION_TIMEOUT_MS)


def candidate_ids(snapshot, case, expected_id):
    matches = set()
    for number, entry in snapshot.entries.items():
        label = f"{entry.label} {entry.preview}".casefold()
        if case.label.casefold() not in label:
            continue
        node = snapshot.resolve(number)
        if expected_id and node["id"] == expected_id:
            matches.add(number)
        elif case.name == "large_deep_dom" and node["tag"] == "td" and node["text"].strip() == case.label:
            matches.add(number)
    return matches


def exercise(page, task, case, api_key, encoding, trace, row):
    local = case.local_path is not None
    oracle = prepare_local(page, case) if local else prepare(page, task)
    virtual = case.name == "virtual_order"
    expected_id = None
    if virtual:
        if oracle.count():
            raise AssertionError("The virtual order was already present before scrolling")
    else:
        oracle.wait_for(state="visible", timeout=NAVIGATION_TIMEOUT_MS)
        row["oracle_available"] = True
        expected_id = case.target or oracle.get_attribute("id")

    with Indexer(page) as indexer:
        snapshot = indexer.capture()
        if snapshot.warnings:
            raise RuntimeError("Incomplete index capture: a frame could not be inspected")
        row.update(index=snapshot.text, index_tokens=len(encoding.encode_ordinary(snapshot.text)))
        ids = candidate_ids(snapshot, case, expected_id)
        if virtual:
            # The evaluator can scroll to prove the target exists. The audited turn only gets the original index.
            reveal_virtual_target(page, oracle)
            row["oracle_available"] = True
            final_id = oracle.get_attribute("id")
            row["oracle_after_scroll"] = final_id
            ids = set()  # Absence was established before scrolling; the original index cannot identify Order 075.
        row["target_identifiable"] = bool(ids)
        row["target_candidates"] = sorted(ids)
        if not ids:
            row["reason"] = "The evaluator found the target, but the initial index did not present it."
            mark_result(row)
            return

        body = model_request(snapshot.text, "thought_first", goal=case.goal)
        row.update(
            tokens=sum(len(encoding.encode_ordinary(message["content"])) for message in body["messages"]),
            model_calls=1,
        )
        try:
            plan = request_plan(api_key, body, row)
            validate_plan(plan)
        except (BlockedAction, ValueError):
            row.update(plan_correct=False, reason="The model returned an invalid action proposal.")
            mark_result(row)
            return
        row.update(proposed_action=plan["action"], proposed_id=plan["element_id"])
        correct = plan["action"] == "click" and plan["element_id"] in ids
        row["plan_correct"] = correct
        if not correct:
            row["reason"] = "The initial index showed the verified target, but the proposal did not choose it."
            mark_result(row)
            return

        if case.name != "covered_confirm":
            row["execution"] = "target_selection_verified"
            mark_result(row, reached=True)
            return
        if page.url != BASE_URL + "/" or oracle.get_attribute("id") != case.target:
            raise RuntimeError("The overlay action no longer points to the local fixture")
        blocker = oracle.evaluate("""button => {
            const r = button.getBoundingClientRect();
            return document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)?.id;
        }""")
        row["click_point_receiver"] = blocker
        try:
            capture = CaptureRun(trace)
            row["run_id"] = capture.run_id
            capture.stepAndCapture(
                page, "audit_covered_click", "try the authorized covered button",
                lambda: oracle.click(timeout=EXPECTED_TIMEOUT_MS),
            )
        except TimeoutError:
            if blocker == "overlay" and page.locator("#overlay-status").inner_text() == "Ready":
                row.update(execution="blocked_by_overlay", reason="The correct click timed out under the known overlay.")
        mark_result(row, reached=page.locator("#overlay-status").inner_text() == "Confirmed")


def audit_live(api_key, trace, audit_id, target, max_attempts):
    encoding = tiktoken.get_encoding(ENCODING)
    tasks = {task["id"]: task for task in json.loads((ROOT / "tasks.json").read_text())}
    rows, classified = [], 0
    with ExitStack() as stack:
        with trace_step(trace, "error_audit_startup", BASE_URL, "launch the audit browser") as row:
            row.update(cohort="indexed_single_turn", audit_id=audit_id)
            server = stack.enter_context(LabServer())
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            stack.callback(thread.join)
            stack.callback(server.shutdown)
            playwright = stack.enter_context(sync_playwright())
            browser = playwright.chromium.launch(timeout=STARTUP_TIMEOUT_MS, chromium_sandbox=True)
            stack.callback(browser.close)
        for attempt in range(1, max_attempts + 1):
            case = CASES[(attempt - 1) % len(CASES)]
            task = tasks.get(case.name)
            url = BASE_URL + case.local_path if case.local_path else task["url"]
            with trace_step(trace, "error_audit_attempt", url, case.name) as row, ExitStack() as visit:
                row.update(cohort="indexed_single_turn", audit_id=audit_id, trial=attempt, model_calls=0,
                           controlled=case.local_path is not None, token_encoding=ENCODING)
                try:
                    if case.local_path is not None:
                        context = new_context(visit, browser)
                    else:
                        context = browser.new_context(service_workers="block")
                        visit.callback(context.close)
                        context.route("**/*", allowed_request)
                        context.set_default_timeout(ACTION_TIMEOUT_MS)
                        context.set_default_navigation_timeout(NAVIGATION_TIMEOUT_MS)
                    exercise(context.new_page(), task, case, api_key, encoding, trace, row)
                except (Error, RuntimeError, AssertionError) as error:
                    row.update(bucket=None, task_outcome="unclassified", evidence_error=type(error).__name__,
                               reason=str(error).splitlines()[0])
                except OSError as error:
                    row.update(bucket=None, task_outcome="unclassified", evidence_error=type(error).__name__,
                               reason="Model transport failure; ending this audit run.", abort=True)
            rows.append(row)
            classified += row["bucket"] is not None
            if classified == target or row.get("abort"):
                break
    return log_summary(trace, "indexed_single_turn", rows, target, audit_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--legacy-dir", type=Path, help="Audit the ten archived Chapter 0 raw failure artifacts")
    mode.add_argument("--live", action="store_true", help="Collect fresh indexed single-turn failures")
    parser.add_argument("--env-file", help="Read DEEPSEEK_API_KEY from a local dotenv file")
    parser.add_argument("--max-attempts", type=int, default=MAX_ATTEMPTS)
    args = parser.parse_args()
    trace = Path(os.environ.get("TRACE_PATH", ROOT / "outputs" / "error-audit.jsonl"))
    audit_id = uuid4().hex
    if args.legacy_dir:
        if not args.legacy_dir.is_dir():
            parser.error("--legacy-dir must be an existing directory")
        audit_history(args.legacy_dir, trace, audit_id)
        return
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key and args.env_file:
        from dotenv import dotenv_values

        api_key = dotenv_values(args.env_file).get("DEEPSEEK_API_KEY")
    if not api_key or args.max_attempts < TARGET_FAILURES:
        parser.error("--live needs a DeepSeek key and room for at least 30 attempts")
    summary = audit_live(api_key, trace, audit_id, TARGET_FAILURES, args.max_attempts)
    if not summary["complete"]:
        raise SystemExit(f"Audit incomplete: {summary['classified_failures']}/{TARGET_FAILURES} classified failures.")


if __name__ == "__main__":
    main()
