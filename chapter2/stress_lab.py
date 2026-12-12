"""Check the index against recycled order rows and nested Shadow DOM."""

import os
import re
from contextlib import ExitStack
from pathlib import Path
from threading import Thread

import tiktoken
from playwright.sync_api import expect, sync_playwright

from chapter1.metrics import trace_step
from chapter1.runner import STARTUP_TIMEOUT_MS, open_allowed, origin
from chapter1.testbed import BASE_URL, LabServer, new_context

from .check_indexer import ENCODING, require_target
from .indexer import Indexer

ROOT = Path(__file__).resolve().parents[1]
LAB_URL = BASE_URL + "/stress"
TARGET = 75
ORDER = re.compile(r"Order (\d+)")


def indexed_orders(snapshot):
    rows = []
    for entry in snapshot.entries.values():
        match = ORDER.fullmatch(entry.label)
        if entry.role == "button" and match:
            rows.append(int(match.group(1)))
    return rows


def count_snapshot(row, snapshot, encoding):
    row.update(
        tokens=len(encoding.encode_ordinary(snapshot.text)), token_encoding=encoding.name,
        indexed_entries=len(snapshot.entries), indexed_orders=indexed_orders(snapshot),
    )
    if snapshot.warnings:
        raise AssertionError(f"Frame inspection warnings: {snapshot.warnings}")


def check_stress(page, trace, encoding, *, capture=None, include_widget=True):
    target_label = f"Order {TARGET:03d}"

    def act(step, action, execute):
        if capture is None:
            return execute()
        return capture.stepAndCapture(page, step, action, execute)

    with trace_step(trace, "stress_load", LAB_URL, "open the local stress fixture"):
        response = open_allowed(page, LAB_URL, {origin(BASE_URL)})
        if response is None or not response.ok:
            raise RuntimeError("Could not load the stress fixture")
        expect(page.get_by_role("button", name="Order 001", exact=True)).to_be_visible()

    with Indexer(page) as indexer:
        with trace_step(trace, "virtual_before_scroll", LAB_URL, "index the top of the list") as row:
            before = indexer.capture()
            count_snapshot(row, before, encoding)
            row["configured_total"] = int(page.locator("#orders").get_attribute("data-row-count"))
            row["mounted_rows"] = page.locator("#slots button").count()
            if row["indexed_orders"] != list(range(1, 9)) or row["mounted_rows"] != 8:
                raise AssertionError("Expected only the first eight orders in the live DOM")
            old_id = require_target(before, "Order 001", "order-slot-1")

        with trace_step(trace, "virtual_scroll", LAB_URL, "scroll the list to the target order") as row:
            viewport = page.locator("#orders")
            scroll = """(list, order) => {
                list.scrollTop = (order - 1) * Number(list.dataset.rowHeight);
            }"""
            act("eval_scroll", "scroll to the requested order window", lambda: viewport.evaluate(scroll, TARGET))
            target = page.get_by_role("button", name=target_label, exact=True)
            expect(target).to_be_visible()
            row["scroll_top_px"] = viewport.evaluate("list => list.scrollTop")
            row["old_id"] = old_id
            row["old_id_original_label"] = before.entries[old_id].label
            row["old_id_now_resolves_to"] = before.resolve(old_id)["text"]
            if row["old_id_now_resolves_to"] != target_label:
                raise AssertionError("The fixture should reuse the old DOM button for the target")

        with trace_step(trace, "virtual_after_scroll", LAB_URL, "index the newly mounted rows") as row:
            after = indexer.capture()
            count_snapshot(row, after, encoding)
            row["mounted_rows"] = page.locator("#slots button").count()
            if row["indexed_orders"] != list(range(TARGET, TARGET + 8)) or row["mounted_rows"] != 8:
                raise AssertionError("Expected the scrolled window and no earlier rows")
            row["target_element_id"] = require_target(after, target_label, "order-slot-1")
            try:
                before.resolve(old_id)
            except RuntimeError:
                row["superseded_id_rejected"] = True
            else:
                raise AssertionError("A superseded snapshot should reject all its IDs")
            act("eval_select_order", "select the newly indexed order", target.click)
            expect(page.locator("#order-status")).to_have_text(f"{target_label} selected")

        if not include_widget:
            return
        with trace_step(trace, "nested_shadow", LAB_URL, "resolve and click through two open shadow roots") as row:
            widget_id = require_target(after, "Confirm widget", "nested-confirm")
            row["element_id"] = widget_id
            widget = page.locator("#nested-confirm")
            row["shadow_hosts"] = widget.evaluate("""button => {
                const inner = button.getRootNode();
                return [inner.host.id, inner.host.getRootNode().host.id];
            }""")
            row["closed_root_indexed"] = any(
                entry.label == "Closed widget control" for entry in after.entries.values()
            )
            if row["shadow_hosts"] != ["inner-widget", "outer-widget"] or row["closed_root_indexed"]:
                raise AssertionError("Unexpected shadow boundaries in the index")
            widget.click()
            expect(page.locator("#widget-status")).to_have_text("Widget confirmed")


def main():
    trace = Path(os.environ.get("TRACE_PATH", ROOT / "outputs" / "chapter1.jsonl"))
    encoding = tiktoken.get_encoding(ENCODING)
    with ExitStack() as stack:
        with trace_step(trace, "stress_startup", LAB_URL, "start local fixture and Chromium"):
            server = stack.enter_context(LabServer())
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            stack.callback(thread.join)
            stack.callback(server.shutdown)
            playwright = stack.enter_context(sync_playwright())
            browser = playwright.chromium.launch(timeout=STARTUP_TIMEOUT_MS)
            stack.callback(browser.close)
            page = new_context(stack, browser).new_page()
        check_stress(page, trace, encoding)


if __name__ == "__main__":
    main()
