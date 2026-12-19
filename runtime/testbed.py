"""Run the four deterministic browser traps and event checks in the local lab."""

import os
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread
from time import sleep

from playwright.sync_api import TimeoutError, expect, sync_playwright

from .browser_events import choose_file, open_tab, read_download
from .capture import CaptureRun
from .metrics import trace_step
from .runner import ACTION_TIMEOUT_MS, NAVIGATION_TIMEOUT_MS, STARTUP_TIMEOUT_MS, open_allowed, origin

BASE_URL = "http://127.0.0.1:8765"
EXPECTED_TIMEOUT_MS = 400
RECEIPT = b"Local lab receipt\n"
SUBMISSION_RECEIPT = b"submission,status\nLAB-001,recorded\n"


class LabServer(ThreadingHTTPServer):
    def __init__(self):
        self.page_html = Path(__file__).with_name("testbed.html").read_bytes()
        self.payment_attempts = 0
        self.payment_lock = Lock()
        super().__init__(("127.0.0.1", 8765), LabHandler)

    def attempts(self):
        with self.payment_lock:
            return self.payment_attempts


class LabHandler(BaseHTTPRequestHandler):
    def reply(self, status, content_type, body, **headers):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/":
            self.reply(200, "text/html; charset=utf-8", self.server.page_html)
        elif self.path in ("/security", "/stress"):
            name = self.path.removeprefix("/") + "_fixture.html"
            fixture = Path(__file__).resolve().parents[1] / "perception" / name
            self.reply(200, "text/html; charset=utf-8", fixture.read_bytes())
        elif self.path == "/evidence":
            fixture = Path(__file__).resolve().parents[1] / "agent_loop" / "evidence_fixture.html"
            self.reply(200, "text/html; charset=utf-8", fixture.read_bytes())
        elif self.path in ("/vision", "/modal"):
            fixture = Path(__file__).resolve().parents[1] / "recovery" / (self.path[1:] + "_fixture.html")
            self.reply(200, "text/html; charset=utf-8", fixture.read_bytes())
        elif self.path == "/orders":
            attempts = self.server.attempts()
            status = "Order recorded" if attempts else "No order"
            order_id = "LAB-PAY-001" if attempts == 1 else ""
            body = (
                '<!doctype html><title>Orders</title><h1>Orders</h1>'
                f'<p role="status" data-attempts="{attempts}" data-order-id="{order_id}">{status}</p>'
            )
            self.reply(200, "text/html; charset=utf-8", body.encode())
        elif self.path == "/download":
            self.reply(
                200, "text/plain", RECEIPT,
                **{"Content-Disposition": 'attachment; filename="receipt.txt"'},
            )
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path == "/pay":
            with self.server.payment_lock:
                self.server.payment_attempts += 1
            self.reply(202, "application/json", b'{"state":"recorded"}')
        elif self.path == "/save":
            sleep(0.4)
            self.reply(500, "application/json", b'{"state":"not_saved"}')
        elif self.path == "/submit-receipt":
            self.reply(
                200, "text/csv", SUBMISSION_RECEIPT,
                **{"Content-Disposition": 'attachment; filename="submission.csv"'},
            )
        else:
            self.send_error(404)

    def log_message(self, *_args):
        pass


def new_context(stack, browser, **options):
    context = browser.new_context(service_workers="block", **options)
    stack.callback(context.close)
    context.set_default_timeout(ACTION_TIMEOUT_MS)
    context.set_default_navigation_timeout(NAVIGATION_TIMEOUT_MS)

    def guard(route):
        if origin(route.request.url) == origin(BASE_URL):
            route.continue_()
        else:
            route.abort("blockedbyclient")

    context.route("**/*", guard)
    return context


def load_fixture(page):
    response = open_allowed(page, BASE_URL + "/", {origin(BASE_URL)})
    if response is None or not response.ok:
        raise RuntimeError("Could not load the lab page")


def check_blur(page, trace, capture):
    with trace_step(trace, "blur_validation", page.url, "fill invalid email and move focus"):
        email = page.get_by_role("textbox", name="Email")
        capture(page, "fill_invalid_email", "fill invalid email", lambda: email.fill("invalid"))
        error = page.locator("#email-error")
        expect(error).to_be_hidden()
        capture(page, "blur_email", "press Tab", lambda: email.press("Tab"))
        expect(error).to_be_visible()
        expect(error).to_have_text("Enter a valid email address.")


def check_traps(page, server, trace, capture):
    check_blur(page, trace, capture)
    with trace_step(trace, "changing_class", page.url, "reload and click by role and name") as row:
        button = page.get_by_role("button", name="Confirm changing button")
        before = button.get_attribute("class")
        capture(page, "reload_testbed", "reload the testbed", lambda: page.reload(wait_until="domcontentloaded"))
        after = button.get_attribute("class")
        row.update(class_before=before, class_after=after)
        if not before or not after or before == after:
            raise RuntimeError("Expected the button's class to change")
        expect(page.locator(f".{before}")).to_have_count(0)
        capture(page, "click_changing_button", "click by role and name", button.click)
        expect(page.locator("#class-status")).to_have_text("Confirmed")

    check_overlay(page, trace, capture)
    check_payment(page, server, trace, capture)


def check_overlay(page, trace, capture, *, diagnose=None):
    with trace_step(trace, "transparent_overlay", page.url, "test click before and after dismissing overlay") as row:
        show_overlay = page.get_by_role("button", name="Show overlay")
        capture(page, "show_overlay", "show the transparent overlay", show_overlay.click)
        covered = page.get_by_role("button", name="Confirm covered button")
        if diagnose is not None:
            feedback = diagnose(covered)
            if not feedback or feedback["code"] != "obscured" or feedback["blocker"] != "overlay":
                raise RuntimeError(f"Expected the known dismissible overlay, got {feedback}")
            row.update(observed="blocked_before_click", aci_feedback=feedback, recovery="press Escape")
        else:
            intercepts = covered.evaluate("""button => {
                const rect = button.getBoundingClientRect();
                return document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2)?.id === 'overlay';
            }""")
            if not intercepts:
                raise RuntimeError("Overlay did not cover the button's click point")
            try:
                capture(
                    page, "click_covered_button", "try to click through the overlay",
                    lambda: covered.click(timeout=EXPECTED_TIMEOUT_MS),
                )
            except TimeoutError:
                row["observed"] = "timeout"
            else:
                raise RuntimeError("The covered button clicked through the overlay")
        expect(page.locator("#overlay-status")).to_have_text("Ready")
        capture(page, "dismiss_overlay", "press Escape", lambda: page.keyboard.press("Escape"))
        capture(page, "click_uncovered_button", "click after dismissing the overlay", covered.click)
        expect(page.locator("#overlay-status")).to_have_text("Confirmed")

def check_payment(page, server, trace, capture):
    pay_url = BASE_URL + "/pay"
    requests = []

    def record_pay(request):
        if request.method == "POST" and request.url == pay_url:
            requests.append(request)

    page.on("request", record_pay)
    pay = page.get_by_role("button", name="Pay", exact=True)
    ui_status = page.locator("#pay-status")

    def submit_payment():
        with page.expect_response(
            lambda response: response.url == pay_url and response.request.method == "POST",
            timeout=ACTION_TIMEOUT_MS,
        ) as payment:
            pay.click()
        return payment.value.status

    def open_orders():
        orders = open_tab(page.context, page.get_by_role("link", name="Orders"))
        orders.wait_for_url(BASE_URL + "/orders", wait_until="domcontentloaded")
        return orders

    with trace_step(trace, "pay_before_hydration", page.url, "click Pay before the handler is installed") as row:
        capture(page, "click_pay_before_setup", "click Pay before the handler is installed", pay.click)
        expect(ui_status).to_have_text("Waiting for page setup")
        row.update(post_requests=len(requests), orders_attempts=server.attempts())
        if requests or row["orders_attempts"]:
            raise RuntimeError("The early click unexpectedly reached the payment server")
        finish_loading = page.get_by_role("button", name="Finish loading")
        capture(page, "finish_pay_setup", "click Finish loading", finish_loading.click)
        expect(ui_status).to_have_text("Ready to pay")

    with trace_step(trace, "pay_confirmation", pay_url, "click once and reconcile with Orders") as row:
        row.update(http_status=None, decision="inconclusive_stop")
        try:
            row["http_status"] = capture(page, "submit_pay", "click Pay once and observe the POST response", submit_payment)
        except TimeoutError:
            row["request_observation"] = "response_wait_timed_out"
        row["post_requests"] = len(requests)

        try:
            confirmation = page.get_by_text("Payment confirmed", exact=True)
            capture(
                page, "wait_for_pay_confirmation", "wait for confirmation text",
                lambda: confirmation.wait_for(state="visible", timeout=EXPECTED_TIMEOUT_MS),
            )
        except TimeoutError:
            row["observed"] = "timeout"
        else:
            row["observed"] = "confirmed"

        orders = capture(page, "open_orders", "open and load Orders", open_orders, capture_result_page=True)
        try:
            status = orders.get_by_role("status")
            row["orders_status"] = status.inner_text()
            row["orders_attempts"] = int(status.get_attribute("data-attempts"))
        finally:
            orders.close()

        if row["orders_status"] == "Order recorded":
            row["decision"] = "recorded_do_not_retry"
        if (
            row["observed"] != "timeout" or row["post_requests"] != 1
            or row["http_status"] != 202 or row["orders_attempts"] != 1
            or row["decision"] != "recorded_do_not_retry"
        ):
            raise RuntimeError("Payment evidence differed from the expected recorded-order timeout")


def check_files_and_state(stack, browser, page, trace, capture):
    with trace_step(trace, "file_chooser", page.url, "open the chooser and select a synthetic file"):
        choose = page.get_by_role("button", name="Choose file")
        capture(
            page, "choose_file", "open chooser and supply the synthetic file",
            lambda: choose_file(page, choose, "fixture.txt", b"lab upload"),
        )
        expect(page.locator("#selected-file")).to_have_text("fixture.txt")

    with trace_step(trace, "download", page.url, "download and verify exact receipt bytes") as row:
        receipt = page.get_by_role("link", name="Download receipt")
        name, content = capture(page, "download_receipt", "click and read receipt download", lambda: read_download(page, receipt))
        row["download_bytes"] = len(content)
        if name != "receipt.txt" or content != RECEIPT:
            raise RuntimeError("Downloaded file did not match the fixture")

    with trace_step(trace, "storage_state", page.url, "save and restore browser state in a fresh context"):
        save = page.get_by_role("button", name="Save preferences")
        capture(page, "save_preferences", "click Save preferences", save.click)
        state_path = trace.with_name("runtime-storage.json")
        page.context.storage_state(path=state_path)
        restored = new_context(stack, browser, storage_state=state_path)
        restored_page = restored.new_page()
        capture(restored_page, "load_restored_page", "load fixture in restored browser context", lambda: load_fixture(restored_page))
        cookies = {cookie["name"]: cookie["value"] for cookie in restored.cookies(BASE_URL)}
        if cookies.get("lab_session") != "fixture" or restored_page.evaluate("localStorage.getItem('lab_theme')") != "dark":
            raise RuntimeError("The saved cookie or local storage value did not survive restore")


def main():
    trace = Path(os.environ.get("TRACE_PATH", "/traces/runtime.jsonl"))
    run = CaptureRun(trace)
    capture = run.stepAndCapture
    with ExitStack() as stack:
        with trace_step(trace, "testbed_startup", BASE_URL, "start the local testbed"):
            server = stack.enter_context(LabServer())
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            stack.callback(thread.join)
            stack.callback(server.shutdown)
        with trace_step(trace, "testbed_chromium", BASE_URL, "launch Chromium and load the testbed"):
            playwright = stack.enter_context(sync_playwright())
            browser = playwright.chromium.launch(timeout=STARTUP_TIMEOUT_MS)
            stack.callback(browser.close)
            context = new_context(stack, browser, accept_downloads=True)
            page = context.new_page()
            capture(page, "load_testbed", "navigate to the lab fixture", lambda: load_fixture(page))
        check_traps(page, server, trace, capture)
        check_files_and_state(stack, browser, page, trace, capture)
        if run.has_capture_errors:
            raise RuntimeError("Some capture files could not be written. See the action records.")


if __name__ == "__main__":
    main()
