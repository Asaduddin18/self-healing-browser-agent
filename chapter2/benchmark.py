"""Measure raw HTML and indexed prompts on five public demo pages."""

import csv
import json
import os
import re
from pathlib import Path
from statistics import mean
from time import perf_counter

import tiktoken
from playwright.sync_api import sync_playwright

from chapter1.metrics import trace_step
from chapter1.runner import ACTION_TIMEOUT_MS, NAVIGATION_TIMEOUT_MS, STARTUP_TIMEOUT_MS, origin

from .indexer import Indexer

ROOT = Path(__file__).resolve().parents[1]
ENCODING = "o200k_base"
CASES = {
    "large_deep_dom": ("42.37", "Find the table cell containing `42.37`."),
    "shadow_dom": ('gear icon', "Find the generate button (gear icon) inside the GUID generator."),
    "iframe_editor": ('Your content goes here.', "Find the editor containing `Your content goes here.`."),
    "dynamic_id": ('Button with Dynamic ID', "Find the Button with Dynamic ID."),
    "demo_login": ('Login', "Find the button that submits the login form."),
}
HOSTS = {"the-internet.herokuapp.com", "uitestingplayground.com", "www.uitestingplayground.com"}


def allowed_request(route):
    address = origin(route.request.url)
    if address and address[1] in HOSTS and address[2] == {"http": 80, "https": 443}[address[0]]:
        route.continue_()
    else:
        route.abort("blockedbyclient")


def prepare(page, task):
    response = page.goto(task["url"], wait_until="domcontentloaded")
    address = origin(page.url)
    if response is None or not response.ok or address is None or address[1] not in HOSTS:
        raise RuntimeError(f"Demo navigation did not reach an allowed page: {page.url}")
    return {
        "large_deep_dom": lambda: page.locator("td").filter(has_text=re.compile(r"^\s*42\.37\s*$")),
        "shadow_dom": lambda: page.locator("guid-generator").locator("#buttonGenerate"),
        "iframe_editor": lambda: page.frame_locator('iframe[id$="_ifr"]').locator("#tinymce"),
        "dynamic_id": lambda: page.get_by_role("button", name="Button with Dynamic ID", exact=True),
        "demo_login": lambda: page.get_by_role("button", name="Login", exact=True),
    }[task["id"]]()


def confirm_target(task_id, snapshot, oracle):
    expected_name, _ = CASES[task_id]
    if task_id == "large_deep_dom":
        matches = [i for i, entry in snapshot.entries.items() if entry.role == "cell" and entry.label == expected_name]
    else:
        matches = [
            i for i, entry in snapshot.entries.items()
            if expected_name.casefold() in f"{entry.label} {entry.preview}".casefold()
        ]
    if len(matches) != 1:
        raise AssertionError(f"Expected one indexed match for {expected_name!r}, found {len(matches)}")
    number = matches[0]
    resolved = snapshot.resolve(number)
    if not resolved["visible"]:
        raise AssertionError("Indexed node is not visible")
    if task_id == "large_deep_dom":
        if resolved["tag"] != "td" or resolved["text"].strip() != expected_name:
            raise AssertionError("The retained text is not the target table cell")
    elif task_id == "demo_login":
        if not resolved["submit"] or resolved["text"].strip() != expected_name:
            raise AssertionError("The indexed Login item is not the submit button")
    elif not resolved["id"] or resolved["id"] != oracle.get_attribute("id"):
        raise AssertionError("The indexed item did not resolve to the expected node")
    if task_id == "iframe_editor" and not resolved["editable"]:
        raise AssertionError("The frame's editor resolved, but the browser reports it is not editable")
    return number


def measure(page, task, historical_tokens, encoding, trace):
    case = task["id"]
    with trace_step(trace, "indexer_benchmark", task["url"], case) as row:
        row.update(task=case, historical_raw_tokens=historical_tokens, token_encoding=ENCODING)
        oracle = prepare(page, task)
        oracle.wait_for(state="visible", timeout=NAVIGATION_TIMEOUT_MS)
        _, goal = CASES[case]
        header = f"Goal: {goal}\nReturn only the requested target.\n\n"
        start = perf_counter()
        raw_html = page.content()
        raw_tokens = len(encoding.encode_ordinary(header + "Raw HTML:\n" + raw_html))
        row.update(raw_tokens=raw_tokens, raw_latency_ms=round((perf_counter() - start) * 1_000, 3))

        with Indexer(page) as indexer:
            start = perf_counter()
            requested_cell = CASES[case][0] if case == "large_deep_dom" else None
            snapshot = indexer.capture(requested_cell=requested_cell)
            tokens = len(encoding.encode_ordinary(header + "Indexed page:\n" + snapshot.text))
            row.update(
                tokens=tokens, index_latency_ms=round((perf_counter() - start) * 1_000, 3),
                entries=len(snapshot.entries), reduction_pct=round((1 - tokens / raw_tokens) * 100, 2),
                frame_warnings=snapshot.warnings, index=snapshot.text, target_resolved=False,
            )
            if snapshot.warnings:
                raise RuntimeError("One or more frames could not be indexed")
            row["element_id"] = confirm_target(case, snapshot, oracle)
            row["target_resolved"] = True
            if case == "large_deep_dom" and tokens > raw_tokens * 0.1:
                raise AssertionError("The deep table did not hit 90% token reduction")


def main():
    trace = Path(os.environ.get("TRACE_PATH", ROOT / "outputs" / "chapter1.jsonl"))
    tasks = json.loads((ROOT / "tasks.json").read_text())
    with (ROOT / "benchmarks" / "chapter0-baseline.csv").open(newline="") as file:
        historical = list(csv.DictReader(file))
    encoding = tiktoken.get_encoding(ENCODING)
    failed = []
    with sync_playwright() as playwright:
        with trace_step(trace, "benchmark_chromium", "about:blank", "launch the benchmark browser"):
            browser = playwright.chromium.launch(timeout=STARTUP_TIMEOUT_MS, chromium_sandbox=True)
        try:
            for task in tasks:
                case = task["id"]
                if case not in CASES:
                    continue
                context = browser.new_context(service_workers="block")
                try:
                    context.route("**/*", allowed_request)
                    context.set_default_timeout(ACTION_TIMEOUT_MS)
                    context.set_default_navigation_timeout(NAVIGATION_TIMEOUT_MS)
                    counts = [int(r["tiktoken_input_tokens"]) for r in historical if r["task"] == case]
                    measure(context.new_page(), task, mean(counts), encoding, trace)
                except Exception as error:
                    failed.append(case)
                    print(f"{case}: {error}", flush=True)
                finally:
                    context.close()
        finally:
            browser.close()
    if failed:
        raise SystemExit("Benchmark checks failed: " + ", ".join(failed))


if __name__ == "__main__":
    main()
