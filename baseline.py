"""Stage 1 benchmark. After approval, set DEEPSEEK_API_KEY and pass --run."""

import argparse
import csv
import json
import os
import re
from pathlib import Path
from time import perf_counter
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import tiktoken
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
MODEL = "deepseek-flash"
ENCODING = "o200k_base"
TRIALS = 5


def raw_html_answer(page, goal, api_key, encoding, log):
    """Capture one unmodified page, send one request, and return its text."""
    log["phase"] = "snapshot"
    html = page.content()
    prompt = f"Goal: {goal}\nReturn only the requested answer or selector.\n\nRaw HTML:\n{html}"
    log["raw_prompt"] = prompt
    log["tiktoken_input_tokens"] = len(encoding.encode_ordinary(prompt))
    body = {
        "model": MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "thinking": {"type": "disabled"},
        "max_tokens": 128,
    }
    request = Request(
        "https://api.deepseek.com/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    log["phase"] = "deepseek"
    try:
        with urlopen(request, timeout=60) as response:
            log["raw_response"] = response.read().decode("utf-8")
    except HTTPError as error:
        with error:
            log["raw_response"] = error.read().decode("utf-8", errors="replace")
        raise
    result = json.loads(log["raw_response"])
    log["deepseek_input_tokens"] = result["usage"]["prompt_tokens"]
    return result["choices"][0]["message"]["content"]


def prepare_page(page, task):
    response = page.goto(task["url"], wait_until="domcontentloaded")
    if response is None or not response.ok:
        raise ValueError(f"Could not load {task['url']}: {response.status if response else 'no response'}")
    if "entry_link" in task:
        page.get_by_role("link", name=task["entry_link"], exact=True).click()
    if "expected_output_from" in task:
        pattern = re.compile(r"^" + re.escape(task["expected_output_from"]) + r"([0-9.]+%)$")
        label = page.get_by_text(pattern)
        label.wait_for(state="visible")
        return pattern.fullmatch(label.inner_text().strip()).group(1)
    return task["expected_output"]


def submit_login(page, task, selector, log):
    log["phase"] = "login_action"
    for label, value in task["credentials"].items():
        page.get_by_label(label, exact=True).fill(value)
    page.locator("css=" + selector).click()
    log["phase"] = "login_verification"
    page.wait_for_url(task["expected_url"], wait_until="domcontentloaded")
    flash = page.locator("#flash.success")
    flash.wait_for(state="visible")
    return flash.inner_text().strip().removesuffix("×").strip()


def run_trial(page, task, trial, api_key, encoding):
    log = {
        "task": task["id"],
        "trial": trial,
        "model": MODEL,
        "tiktoken_encoding": ENCODING,
        "phase": "page_setup",
        "status": "fail",
        "reason": "",
        "tiktoken_input_tokens": None,
        "deepseek_input_tokens": None,
        "expected_output": None,
        "actual_output": None,
        "raw_prompt": None,
        "raw_response": None,
    }
    start = perf_counter()
    try:
        log["expected_output"] = prepare_page(page, task)
        answer = raw_html_answer(page, task["goal"], api_key, encoding, log)
        log["phase"] = "model_output"
        if not answer or not answer.strip():
            raise ValueError("Empty model output")
        log["actual_output"] = submit_login(page, task, answer.strip(), log) if "credentials" in task else answer
        log["phase"] = "exact_match"
        if log["actual_output"] == log["expected_output"]:
            log["status"] = "pass"
        else:
            log["reason"] = "output_mismatch"
    except Exception as error:
        log["reason"] = f"{log['phase']}: {type(error).__name__}"
        log["error_detail"] = str(error)
    finally:
        log["latency_seconds"] = round(perf_counter() - start, 6)
    return log


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true", help="Run the approved 15-trial batch")
    if not parser.parse_args().run:
        parser.error("Pass --run only after Checkpoint 1 approval.")
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        parser.error("Set DEEPSEEK_API_KEY in the environment before running.")

    tasks = [
        task for task in json.loads((ROOT / "tasks.json").read_text(encoding="utf-8"))
        if "selector_check" not in task
    ]
    encoding = tiktoken.get_encoding(ENCODING)
    fields = [
        "task", "trial", "model", "status", "reason", "phase", "tiktoken_encoding",
        "tiktoken_input_tokens", "deepseek_input_tokens", "latency_seconds",
        "expected_output", "actual_output", "failure_log",
    ]
    results_path = ROOT / "results.csv"
    failures_path = ROOT / "failures"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        with results_path.open("x", encoding="utf-8", newline="") as results:
            writer = csv.DictWriter(results, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            for task in tasks:
                for trial in range(1, TRIALS + 1):
                    page = browser.new_page()
                    page.set_default_timeout(15_000)
                    try:
                        log = run_trial(page, task, trial, api_key, encoding)
                    finally:
                        page.close()
                    if log["status"] == "fail":
                        failures_path.mkdir(exist_ok=True)
                        filename = failures_path / f"{task['id']}-{trial}.json"
                        log["failure_log"] = str(filename.relative_to(ROOT))
                        filename.write_text(json.dumps(log, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                    writer.writerow(log)
                    results.flush()
                    print(f"{task['id']} {trial}/{TRIALS}: {log['status']}", flush=True)


if __name__ == "__main__":
    main()
