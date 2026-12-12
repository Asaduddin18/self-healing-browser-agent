"""Exercise the flat index with deterministic browser fixtures."""

import os
from html import escape
from pathlib import Path

import tiktoken
from playwright.sync_api import expect, sync_playwright

from chapter1.metrics import trace_step
from chapter1.runner import ACTION_TIMEOUT_MS, STARTUP_TIMEOUT_MS

from .indexer import Indexer

URL = "about:blank"
ENCODING = "o200k_base"


def prepare_fixture(page):
    editor = '<div id="editor" contenteditable="true">Nested editor text</div>'
    inner = f'<iframe title="Inner" srcdoc="{escape(editor, quote=True)}"></iframe>'
    page.set_content(f"""
        <button id="native">Confirm</button>
        <div id="clickable" onclick="this.dataset.clicked='yes'">Roleless action</div>
        <ul onclick="this.dataset.clicked='yes'">
          <li id="option" style="cursor:pointer">Mumbai</li>
        </ul>
        <button id="hidden" hidden>Hidden test button</button>
        <div id="host"></div>
        <output id="shadow-status">Ready</output>
        <div id="closed-host"></div>
        <iframe title="Outer" srcdoc="{escape(inner, quote=True)}"></iframe>
    """)
    page.evaluate("""() => {
        const shadow = document.querySelector('#host').attachShadow({mode: 'open'});
        shadow.innerHTML = '<button id="shadow-button">Generate</button>';
        shadow.querySelector('#shadow-button').addEventListener('click', () => {
            document.querySelector('#shadow-status').textContent = 'Generated';
        });
        document.querySelector('#closed-host').attachShadow({mode: 'closed'}).innerHTML =
            '<button>Closed test button</button>';
    }""")
    expect(page.locator("#shadow-button")).to_be_visible()
    editor = page.frame_locator('iframe[title="Outer"]').frame_locator('iframe[title="Inner"]').locator("#editor")
    expect(editor).to_be_visible()


def require_target(snapshot, label, expected_dom_id, source=None):
    matches = [(number, entry) for number, entry in snapshot.entries.items() if entry.label == label]
    if len(matches) != 1:
        raise AssertionError(f"Expected one index entry for {label!r}, got {len(matches)}")
    number, entry = matches[0]
    if snapshot.resolve(number)["id"] != expected_dom_id:
        raise AssertionError(f"Index {number} resolved to the wrong DOM node")
    if source is not None and entry.source != source:
        raise AssertionError(f"Expected {source} for {label!r}, got {entry.source}")
    return number


def run_checks(page, trace):
    encoding = tiktoken.get_encoding(ENCODING)
    with trace_step(trace, "indexer_fixture", URL, "load indexer fixture"):
        prepare_fixture(page)
    with Indexer(page) as indexer:
        with trace_step(trace, "indexer_snapshot", URL, "build Chromium AX and DOM index") as row:
            snapshot = indexer.capture()
            row.update(
                tokens=len(encoding.encode_ordinary(snapshot.text)), token_encoding=ENCODING,
                entries=len(snapshot.entries), warnings=snapshot.warnings,
            )
            if snapshot.warnings:
                raise RuntimeError("Some Chromium frame targets could not be inspected")
        print(snapshot.text, flush=True)

        with trace_step(trace, "indexer_ax_button", URL, "resolve native button from its index") as row:
            number = require_target(snapshot, "Confirm", "native", "ax")
            row["element_id"] = number
        with trace_step(trace, "indexer_roleless", URL, "resolve inline click target and dropdown text") as row:
            row["element_ids"] = [
                require_target(snapshot, "Roleless action", "clickable", "inline-click"),
                require_target(snapshot, "Mumbai", "option", "pointer-cursor"),
            ]
        with trace_step(trace, "indexer_open_shadow", URL, "resolve the button inside an open shadow root") as row:
            row["element_id"] = require_target(snapshot, "Generate", "shadow-button")
            if any(entry.label in {"Hidden test button", "Closed test button"} for entry in snapshot.entries.values()):
                raise AssertionError("The index included a hidden or closed-shadow control")
        with trace_step(trace, "indexer_nested_frame", URL, "resolve the editor in a nested frame") as row:
            editor_id = require_target(snapshot, "Nested editor text", "editor")
            row["element_id"] = editor_id
            if snapshot.entries[editor_id].frame_id == snapshot.entries[number].frame_id:
                raise AssertionError("Nested editor was assigned to the main document")
        with trace_step(trace, "indexer_stale_node", URL, "replace a button and reject its old index"):
            page.locator("#native").evaluate("node => node.replaceWith(node.cloneNode(true))")
            try:
                snapshot.resolve(number)
            except RuntimeError as error:
                if str(error) not in {"Indexed node is detached", "Indexed node is no longer available"}:
                    raise
            else:
                raise AssertionError("An old ID silently resolved after DOM replacement")


def main():
    trace = Path(os.environ.get("TRACE_PATH", "/traces/chapter1.jsonl"))
    with sync_playwright() as playwright:
        with trace_step(trace, "indexer_chromium", URL, "launch the indexer browser"):
            browser = playwright.chromium.launch(timeout=STARTUP_TIMEOUT_MS)
        try:
            context = browser.new_context(service_workers="block")
            context.route("**/*", lambda route: route.abort("blockedbyclient"))
            page = context.new_page()
            page.set_default_timeout(ACTION_TIMEOUT_MS)
            run_checks(page, trace)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
