"""Verify the isolated Chromium container with a local HTTP fixture."""

import os
from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import Error, expect, sync_playwright

from .metrics import trace_step

STARTUP_TIMEOUT_MS = 15_000
NAVIGATION_TIMEOUT_MS = 10_000
ACTION_TIMEOUT_MS = 5_000
EXPECTED_SHM_BYTES = 2 * 1024**3

FIXTURE = b"""<!doctype html>
<html lang="en"><title>Chromium smoke test</title>
<button id="confirm">Confirm</button>
<output id="state" role="status">Ready</output>
<script>
document.querySelector('#confirm').addEventListener('click', () => {
  document.querySelector('#state').textContent = 'Confirmed';
});
</script>
</html>"""


class FixtureHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/":
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(FIXTURE)))
        self.end_headers()
        self.wfile.write(FIXTURE)

    def log_message(self, *_args):
        pass


@contextmanager
def serve_fixture():
    with ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()


def origin(url):
    try:
        parts = urlsplit(url)
        if (
            parts.scheme not in ("http", "https")
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
        ):
            return None
        port = parts.port if parts.port is not None else {"http": 80, "https": 443}[parts.scheme]
        return parts.scheme, parts.hostname, port
    except ValueError:
        return None


def open_allowed(page, url, allowlist):
    if origin(url) not in allowlist:
        raise ValueError(f"Navigation outside the origin allowlist: {url}")
    return page.goto(url, wait_until="domcontentloaded")


def smoke_check(path, port):
    allowed_url = f"http://127.0.0.1:{port}/"
    blocked_url = f"http://localhost:{port}/"
    allowlist = {origin(allowed_url)}
    denied = set()

    def guard(route):
        url = route.request.url
        if origin(url) in allowlist:
            route.continue_()
        else:
            denied.add(url)
            route.abort("blockedbyclient")

    with trace_step(path, "shared_memory", allowed_url, "read /dev/shm capacity") as record:
        shm = os.statvfs("/dev/shm")
        capacity = shm.f_blocks * shm.f_frsize
        record.update(shm_bytes=capacity, expected_shm_bytes=EXPECTED_SHM_BYTES)
        if capacity != EXPECTED_SHM_BYTES:
            raise RuntimeError(f"Expected {EXPECTED_SHM_BYTES} bytes in /dev/shm, got {capacity}")

    with ExitStack() as stack:
        with trace_step(path, "chromium_startup", allowed_url, "launch Chromium") as record:
            playwright = stack.enter_context(sync_playwright())
            browser = playwright.chromium.launch(timeout=STARTUP_TIMEOUT_MS)
            stack.callback(browser.close)
            record["browser_version"] = browser.version
            context = browser.new_context(service_workers="block")
            stack.callback(context.close)
            context.set_default_navigation_timeout(NAVIGATION_TIMEOUT_MS)
            context.set_default_timeout(ACTION_TIMEOUT_MS)
            context.route("**/*", guard)
            page = context.new_page()

        with trace_step(path, "allowed_origin", allowed_url, "load the fixture") as record:
            response = open_allowed(page, allowed_url, allowlist)
            if response is None or not response.ok:
                raise RuntimeError("The fixture did not return a successful response")
            record["http_status"] = response.status

        with trace_step(path, "fixture_click", allowed_url, "click Confirm and verify status"):
            page.get_by_role("button", name="Confirm", exact=True).click()
            expect(page.get_by_role("status")).to_have_text("Confirmed", timeout=ACTION_TIMEOUT_MS)

        with trace_step(path, "blocked_origin", blocked_url, "verify the context blocks navigation"):
            try:
                # Exercise browser-level interception independently of the caller's URL check.
                page.goto(blocked_url, wait_until="domcontentloaded")
            except Error:
                if blocked_url not in denied:
                    raise
            else:
                raise RuntimeError("A disallowed navigation was allowed")


def main():
    path = Path(os.environ.get("TRACE_PATH", "/traces/chapter1.jsonl"))
    with ExitStack() as stack:
        with trace_step(path, "fixture_startup", "http://127.0.0.1", "start loopback HTTP fixture") as record:
            port = stack.enter_context(serve_fixture())
            record["url"] = f"http://127.0.0.1:{port}/"
        smoke_check(path, port)


if __name__ == "__main__":
    main()
