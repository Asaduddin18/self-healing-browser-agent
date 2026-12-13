"""Exercise action approval and outcome evidence on the local fixtures."""

import os
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from functools import partial
from hashlib import sha256
from pathlib import Path
from threading import Thread
from time import perf_counter

import tiktoken
from playwright.sync_api import Error, expect, sync_playwright

from chapter1.browser_events import open_tab
from chapter1.capture import CaptureRun
from chapter1.metrics import trace_step
from chapter1.runner import STARTUP_TIMEOUT_MS, open_allowed, origin
from chapter1.testbed import BASE_URL, SUBMISSION_RECEIPT, LabServer, new_context
from chapter2.security_lab import BlockedAction, validate_plan

from chapter4.memory import WorkingMemory

from .raw_loop import ApprovalRequired, Workflow, run_loop

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE_TIMEOUT_MS = 2_000
FIXTURE_URL = BASE_URL + "/evidence"
ORDERS_URL = BASE_URL + "/orders"


@dataclass(frozen=True)
class Approval:
    url: str
    target_id: str
    effect: str


@dataclass(frozen=True)
class Scenario:
    name: str
    label: str
    approval: Approval
    status_selector: str
    initial_status: str
    request_path: str | None = None


PAY = Scenario("pay", "Pay", Approval(BASE_URL + "/", "pay", "pay"),
               "#pay-status", "Ready to pay", "/pay")
DELETE = Scenario("delete", "Delete draft", Approval(FIXTURE_URL, "delete", "delete"),
                  "#delete-status", "Draft exists")
SAVE = Scenario("optimistic_submit", "Submit changes", Approval(FIXTURE_URL, "optimistic-submit", "submit"),
                "#save-status", "Ready", "/save")
RECEIPT = Scenario("receipt_submit", "Submit for receipt", Approval(FIXTURE_URL, "receipt-submit", "submit"),
                   "#receipt-status", "Ready", "/submit-receipt")


def authorized_target(scenario, grant, page, snapshot, plan):
    validate_plan(plan)
    approval = scenario.approval
    if page.url != approval.url:
        raise BlockedAction("outside_lab")
    if plan["action"] == "stop":
        return None
    if grant != approval:
        raise ApprovalRequired(f"approval_required:{approval.effect}")
    try:
        node = snapshot.resolve(plan["element_id"])
    except (KeyError, RuntimeError) as error:
        raise BlockedAction("unknown_or_stale_id") from error
    if node["id"] != approval.target_id or node["tag"] != "button" or not node["visible"]:
        raise BlockedAction("target_not_authorized")
    return page.locator(f"button#{approval.target_id}")


def read_status(page, selector):
    try:
        return page.locator(selector).inner_text(timeout=EVIDENCE_TIMEOUT_MS).strip()
    except Error:
        return None


class Observer:
    def __init__(self, page, scenario):
        self.page = page
        self.request_url = BASE_URL + scenario.request_path if scenario.request_path else None
        self.before_url = page.url
        self.before_status = read_status(page, scenario.status_selector)
        self.requests = {}
        self.http_statuses = []
        self.response_delays_ms = []
        self.downloads = []
        self.event_errors = {}

    def on_request(self, request):
        if request.method == "POST" and request.url == self.request_url:
            self.requests[request] = perf_counter()

    def on_response(self, response):
        started = self.requests.get(response.request)
        if started is not None:
            self.http_statuses.append(response.status)
            self.response_delays_ms.append(round((perf_counter() - started) * 1_000, 3))

    def on_download(self, download):
        if download.url == self.request_url:
            self.downloads.append(download)

    def wait_for(self, event, items, matches):
        if items:
            return
        try:
            self.page.wait_for_event(event, predicate=matches, timeout=EVIDENCE_TIMEOUT_MS)
        except Error as error:
            self.event_errors[event] = type(error).__name__


@contextmanager
def watch_action(scenario, page):
    observed = Observer(page, scenario)
    listeners = {
        "request": observed.on_request, "response": observed.on_response,
        "download": observed.on_download,
    }
    for event, callback in listeners.items():
        page.on(event, callback)
    try:
        yield observed
    finally:
        for event, callback in listeners.items():
            page.remove_listener(event, callback)


def read_orders(page, capture, turn, memory):
    def open_orders():
        orders = open_tab(page.context, page.get_by_role("link", name="Orders", exact=True))
        orders.wait_for_url(ORDERS_URL, wait_until="domcontentloaded", timeout=EVIDENCE_TIMEOUT_MS)
        return orders

    orders = capture.stepAndCapture(page, f"raw_orders_{turn}", "read the Orders confirmation tab",
                                    open_orders, capture_result_page=True)
    memory.remember_tab(f"orders:{turn}", orders)
    try:
        status = orders.get_by_role("status")
        return {
            "orders_url": orders.url, "orders_status": status.inner_text(),
            "orders_attempts": int(status.get_attribute("data-attempts")),
            "order_id": status.get_attribute("data-order-id") or None,
        }
    finally:
        orders.close()


def inspect_receipt(download, *, expected_name, expected_bytes):
    content = download.path().read_bytes()
    digest = sha256(content).hexdigest()
    return {
        "receipt_name": download.suggested_filename, "receipt_bytes": len(content),
        "receipt_sha256": digest,
        "receipt_matches": download.suggested_filename == expected_name and content == expected_bytes,
    }


def classify(evidence):
    if any(status >= 400 for status in evidence["http_statuses"]):
        return "failed"
    if (evidence["post_requests"] > 1 or evidence.get("orders_attempts", 0) > 1
            or evidence.get("receipt_matches") is False):
        return "failed"
    if (evidence.get("orders_url") == ORDERS_URL and evidence.get("orders_status") == "Order recorded"
            and evidence.get("orders_attempts") == 1):
        return "confirmed"
    if evidence.get("receipt_matches") is True:
        return "confirmed"
    return "inconclusive"


def verify_action(scenario, page, observed, capture, turn, memory):
    evidence = {}
    if scenario.request_path and scenario != RECEIPT:
        observed.wait_for("response", observed.http_statuses, lambda response: response.request in observed.requests)
    if scenario == PAY and page.url == scenario.approval.url:
        try:
            evidence.update(read_orders(page, capture, turn, memory))
        except (Error, ValueError, TypeError) as error:
            evidence["confirmation_error"] = type(error).__name__
    if scenario == RECEIPT:
        observed.wait_for("download", observed.downloads, lambda download: download.url == observed.request_url)
        if observed.downloads:
            try:
                evidence.update(inspect_receipt(
                    observed.downloads[0], expected_name="submission.csv", expected_bytes=SUBMISSION_RECEIPT,
                ))
            except (Error, OSError) as error:
                evidence["receipt_error"] = type(error).__name__
    after_status = read_status(page, scenario.status_selector)
    evidence.update(
        before_url=observed.before_url, after_url=page.url,
        before_status=observed.before_status, after_status=after_status,
        status_changed=after_status is not None and after_status != observed.before_status,
        post_requests=len(observed.requests), http_statuses=observed.http_statuses,
        response_delays_ms=observed.response_delays_ms, event_errors=observed.event_errors,
    )
    outcome = classify(evidence)
    if outcome == "confirmed":
        for name in ("order_id", "receipt_name", "receipt_sha256"):
            if evidence.get(name):
                memory.remember_value(name, evidence[name])
    return outcome, evidence


def choose_label(label, snapshot, _body, row):
    row["mode"] = "scripted"
    number = next((i for i, entry in snapshot.entries.items() if entry.label == label), 0)
    return {"observation": "Practice fixture", "thought": "Choose the requested button",
            "action": "click" if number else "stop", "element_id": number}


def run_case(browser, trace, encoding, scenario, grant, expected):
    capture = CaptureRun(trace)
    with ExitStack() as stack, trace_step(trace, "evidence_case", scenario.approval.url, scenario.name) as row:
        row.update(run_id=capture.run_id, expected=expected, fixture_approval=grant is not None)
        page = new_context(stack, browser, accept_downloads=True).new_page()
        response = open_allowed(page, scenario.approval.url, {origin(BASE_URL)})
        if response is None or not response.ok:
            raise RuntimeError("Could not open the evidence fixture")
        if scenario == PAY:
            page.get_by_role("button", name="Finish loading").click()
        expect(page.locator(scenario.status_selector)).to_have_text(scenario.initial_status)
        workflow = Workflow(
            scenario.label + " on the practice fixture.",
            partial(authorized_target, scenario, grant),
            partial(watch_action, scenario),
            partial(verify_action, scenario),
            effect_id=scenario.name,
        )
        memory = WorkingMemory()
        result = run_loop(page, trace, encoding, partial(choose_label, scenario.label), capture,
                          workflow=workflow, memory=memory)
        row["result"] = result
        if result != expected or capture.has_capture_errors:
            raise AssertionError(f"Expected {expected}, got {result}; capture errors={capture.has_capture_errors}")
        if expected == "blocked":
            if scenario.name in memory.effects:
                raise AssertionError("A blocked action was recorded as dispatched")
            expect(page.locator(scenario.status_selector)).to_have_text(scenario.initial_status)
        elif memory.effects.get(scenario.name) != ["pending", expected]:
            raise AssertionError("The action outcome was not preserved")
        if scenario == PAY and expected == "confirmed":
            if memory.values.get("order_id") != ["LAB-PAY-001"] or not memory.tabs["orders:1"].is_closed():
                raise AssertionError("The verified order ID or Orders tab was not preserved")


def main():
    trace = Path(os.environ.get("TRACE_PATH", ROOT / "outputs" / "chapter1.jsonl"))
    encoding = tiktoken.get_encoding("o200k_base")
    with ExitStack() as stack:
        with trace_step(trace, "evidence_startup", BASE_URL, "start the local fixtures and Chromium"):
            server = stack.enter_context(LabServer())
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            stack.callback(thread.join)
            stack.callback(server.shutdown)
            playwright = stack.enter_context(sync_playwright())
            browser = playwright.chromium.launch(timeout=STARTUP_TIMEOUT_MS)
            stack.callback(browser.close)
        for scenario in (PAY, DELETE, SAVE):
            run_case(browser, trace, encoding, scenario, None, "blocked")
        if server.attempts() != 0:
            raise AssertionError("An unapproved Pay case reached the server")
        for scenario, expected in ((PAY, "confirmed"), (SAVE, "failed"), (RECEIPT, "confirmed")):
            run_case(browser, trace, encoding, scenario, scenario.approval, expected)
        if server.attempts() != 1:
            raise AssertionError("The Pay timeout should cause exactly one registered payment")


if __name__ == "__main__":
    main()
