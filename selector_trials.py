"""Append the Stage 1 selector trials using the unchanged raw HTML runner."""

import argparse
import csv
import json
import os
import re
from time import perf_counter

import tiktoken
from playwright.sync_api import sync_playwright

from baseline import ENCODING, MODEL, ROOT, TRIALS, prepare_page, raw_html_answer

GUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)


def verify_selector(page, task, answer, log):
    if not answer or not answer.strip():
        return "empty_model_output"
    selector = answer.strip()
    log["selector"] = selector
    valid_css = page.evaluate(
        """selector => {
            try {
                document.createDocumentFragment().querySelector(selector);
                return true;
            } catch (error) {
                if (error.name === 'SyntaxError') return false;
                throw error;
            }
        }""",
        selector,
    )
    if not valid_css:
        return "invalid_css_selector"

    check = task["selector_check"]
    if check == "button_after_reload":
        return verify_button_after_reload(page, task, selector, log)
    if check == "visible_text_after_loading":
        log["phase"] = "delayed_rendering_verification"
        page.get_by_text(task["expected_output"], exact=True).wait_for(state="visible")

    target = page.locator(selector if check == "main_page_editor" else f"css={selector}")
    log["match_count"] = target.count()
    if log["match_count"] == 0:
        if check == "main_page_editor":
            return "selector_matched_no_elements_on_main_page"
        return "selector_matched_no_elements"
    if log["match_count"] != 1:
        return "selector_matched_multiple_elements"

    if check == "table_cell":
        log["actual_output"] = target.inner_text().strip()
        if not target.evaluate("element => element.matches('table td, table th')"):
            return "matched_element_is_not_a_table_cell"
        return "" if log["actual_output"] == task["expected_output"] else "table_cell_text_mismatch"

    if check == "visible_text_after_loading":
        log["actual_output"] = target.inner_text().strip()
        if not target.is_visible():
            return "matched_element_is_hidden_after_loading"
        return "" if task["expected_output"] in log["actual_output"] else "delayed_element_text_mismatch"

    if check == "main_page_editor":
        log["actual_output"] = target.evaluate(
            "element => (element.matches('textarea, input') ? element.value : element.innerText).trim()"
        )
        if not target.is_editable():
            return "matched_main_page_element_is_not_editable"
        if not target.is_visible() or log["actual_output"] != task["expected_output"]:
            return "matched_main_page_element_is_not_the_visible_editor"
        return ""

    if check != "generate_guid":
        raise ValueError(f"Unknown selector check: {check}")
    if not target.evaluate(
        """element => element.matches('button') &&
            element.getRootNode().host?.localName === 'guid-generator'"""
    ):
        return "matched_element_is_not_a_button_inside_the_guid_generator"
    field = page.locator("guid-generator #editField")
    log["field_before_click"] = field.input_value()
    log["phase"] = "selector_click"
    target.click()
    log["phase"] = "selector_verification"
    log["actual_output"] = field.input_value()
    if log["actual_output"] == log["field_before_click"]:
        return "click_did_not_change_edit_field"
    return "" if GUID.fullmatch(log["actual_output"]) else "edit_field_did_not_contain_a_guid"


def verify_button_after_reload(page, task, selector, log):
    target = page.locator(f"css={selector}")
    expected = page.get_by_role("button", name=task["button_label"], exact=True)
    log["target_id_before_reload"] = expected.get_attribute("id")
    log["matched_target_before_reload"] = target.count() == 1 and target.and_(expected).count() == 1

    log["phase"] = "page_reload"
    response = page.reload(wait_until="domcontentloaded")
    if response is None or not response.ok:
        raise ValueError(f"Reload did not return a successful response: {response.status if response else 'no response'}")

    log["phase"] = "selector_after_reload"
    log["target_id_after_reload"] = expected.get_attribute("id")
    log["match_count"] = target.count()
    log["actual_output"] = "Selector failed after reload"
    if log["match_count"] == 0:
        if log["matched_target_before_reload"]:
            return "selector_stopped_matching_after_reload"
        return "selector_matched_no_elements_after_reload"
    if log["match_count"] != 1:
        return "selector_matched_multiple_elements_after_reload"
    if target.and_(expected).count() != 1:
        return "selector_matched_wrong_element_after_reload"

    log["phase"] = "selector_click_after_reload"
    target.click()
    if not log["matched_target_before_reload"]:
        log["actual_output"] = "Selector matched the target only after reload"
        return "selector_did_not_match_target_before_reload"
    log["actual_output"] = "Selector clicked the target after reload"
    return ""


def run_trial(page, task, trial, api_key, encoding):
    log = {
        "task": task["id"],
        "trial": trial,
        "model": MODEL,
        "tiktoken_encoding": ENCODING,
        "status": "fail",
        "phase": "page_setup",
        "expected_output": task["expected_output"],
        "actual_output": None,
        "raw_prompt": None,
        "raw_response": None,
    }
    start = perf_counter()
    try:
        prepare_page(page, task)
        if "start_selector" in task:
            log["phase"] = "start_delayed_rendering"
            page.locator(task["start_selector"]).click()
        answer = raw_html_answer(page, task["goal"], api_key, encoding, log)
        log["phase"] = "selector_verification"
        log["reason"] = verify_selector(page, task, answer, log)
        if not log["reason"]:
            log["status"] = "pass"
    except Exception as error:
        log["reason"] = f"{log['phase']}: {type(error).__name__}"
        log["error_detail"] = str(error)
    finally:
        log["latency_seconds"] = round(perf_counter() - start, 6)
    return log


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", help="Read only DEEPSEEK_API_KEY from this dotenv file")
    args = parser.parse_args()
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key and args.env_file:
        from dotenv import dotenv_values

        api_key = dotenv_values(args.env_file).get("DEEPSEEK_API_KEY")
    if not api_key:
        parser.error("Set DEEPSEEK_API_KEY or provide --env-file.")

    tasks = json.loads((ROOT / "tasks.json").read_text(encoding="utf-8"))
    selector_tasks = [task for task in tasks if "selector_check" in task]
    original_trials = {
        (task["id"], trial)
        for task in tasks if "selector_check" not in task
        for trial in range(1, TRIALS + 1)
    }
    failures_path = ROOT / "failures"
    with (ROOT / "results.csv").open("r+", encoding="utf-8", newline="") as results:
        reader = csv.DictReader(results)
        completed = [(row["task"], int(row["trial"])) for row in reader]
        if len(completed) != len(set(completed)) or not original_trials.issubset(completed):
            parser.error("results.csv must contain all original trials and have no duplicated trials.")
        pending = [
            (task, trial)
            for task in selector_tasks
            for trial in range(1, TRIALS + 1)
            if (task["id"], trial) not in completed
        ]
        if not pending:
            print("All selector trials are already recorded.")
            return

        encoding = tiktoken.get_encoding(ENCODING)
        results.seek(0, os.SEEK_END)
        writer = csv.DictWriter(results, fieldnames=reader.fieldnames, extrasaction="ignore")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            for task, trial in pending:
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
                print(f"{task['id']} {trial}/{TRIALS}: {log['status']} {log['reason']}", flush=True)


if __name__ == "__main__":
    main()
