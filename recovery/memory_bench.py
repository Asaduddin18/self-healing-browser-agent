"""Measure memory compaction and optionally rerun the five browser cases."""

import argparse
import json
from pathlib import Path
from uuid import uuid4

import tiktoken
from playwright.sync_api import sync_playwright

from runtime.metrics import trace_step
from runtime.runner import STARTUP_TIMEOUT_MS
from runtime.testbed import BASE_URL
from agent_loop.regression_suite import ENCODING, SUITE, run_variant
from recovery.memory import DuplicateEffect, WorkingMemory

ROOT = Path(__file__).resolve().parents[1]


class ReplayTab:
    def is_closed(self):
        return False


def replay(trace, encoding, run_id, note_limit):
    with trace_step(trace, "memory_replay", "about:blank", "replay a long synthetic workflow") as row:
        memory = WorkingMemory(note_limit)
        orders = ReplayTab()
        memory.begin_effect("pay:practice-order")
        memory.finish_effect("pay:practice-order", "confirmed")
        memory.begin_effect("submit:practice-receipt")
        memory.record_failure("overlay", "Dialog intercepted the receipt click")
        memory.resolve("overlay")
        memory.record_failure("receipt", "Receipt request still pending")
        memory.remember_value("order_id", "LAB-PAY-001")
        memory.remember_value("account", "practice-customer")
        memory.remember_tab("orders", orders)

        for turn in range(1, 25):
            memory.notes.append(
                f"Turn {turn}: inspected panel {turn} of the account dashboard and read the heading. "
                "The active panel changed and the sidebar was still visible."
            )

        for effect_id in ("pay:practice-order", "submit:practice-receipt"):
            try:
                memory.begin_effect(effect_id)
            except DuplicateEffect:
                continue
            raise AssertionError(f"Memory allowed a second attempt at {effect_id}")
        body = {"messages": [{"content": ""}, {"content": ""}]}
        memory.add_to_request(body)
        rendered = memory.render()
        protected = json.loads(rendered)
        del protected["recent"]
        if memory.tabs["orders"] is not orders or protected != {
            "effects": {"pay:practice-order": ["pending", "confirmed"], "submit:practice-receipt": ["pending"]},
            "failures": [["overlay", "Dialog intercepted the receipt click"],
                         ["receipt", "Receipt request still pending"]],
            "blockers": {"receipt": "Receipt request still pending"},
            "values": {"order_id": ["LAB-PAY-001"], "account": ["practice-customer"]},
            "tabs": {"orders": "open"},
        }:
            raise AssertionError("Protected evidence changed during compaction")
        row.update(run_id=run_id, variant="full" if note_limit is None else "compact", turns=24,
                   notes=len(memory.notes), token_encoding=encoding.name,
                   tokens=sum(len(encoding.encode_ordinary(message["content"])) for message in body["messages"]))
    return row


def agent_loop_baseline(path):
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    comparison = next((row for row in reversed(records)
                       if row["step"] == "mini_eval_comparison" and row.get("suite") == SUITE), None)
    if comparison:
        for row in reversed(records):
            if (row["step"] == "mini_eval_summary" and row.get("suite_id") == comparison["aci_suite_id"]
                    and row.get("suite") == SUITE and row.get("token_encoding") == ENCODING
                    and row.get("variant") == "aci" and row.get("model_calls") == 0):
                return row
    raise ValueError("The log is missing a compatible Chapter 3 ACI comparison")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", action="store_true", help="Also rerun the fixed five-case browser suite")
    parser.add_argument("--agent_loop-log", type=Path, default=ROOT / "outputs/mini-eval.jsonl")
    parser.add_argument("--trace", type=Path, default=ROOT / "outputs/memory-lab.jsonl")
    args = parser.parse_args()
    if args.browser and args.trace.resolve() == args.agent_loop_log.resolve():
        parser.error("The Chapter 3 baseline and Chapter 4 trace need separate paths")
    encoding = tiktoken.get_encoding(ENCODING)
    run_id = uuid4().hex
    full = replay(args.trace, encoding, run_id, None)
    compact = replay(args.trace, encoding, run_id, 6)
    with trace_step(args.trace, "memory_comparison", "about:blank", "compare recorded memory sizes") as row:
        row.update(run_id=run_id, turns=compact["turns"], dropped_notes=full["notes"] - compact["notes"],
                   full_tokens=full["tokens"], compact_tokens=compact["tokens"],
                   reduction_pct=round(100 * (1 - compact["tokens"] / full["tokens"]), 2),
                   full_latency_ms=full["latency_ms"], compact_latency_ms=compact["latency_ms"])

    if args.browser:
        with trace_step(args.trace, "memory_eval_baseline", BASE_URL, "read the existing Chapter 3 benchmark") as row:
            before = agent_loop_baseline(args.agent_loop_log)
            row.update(run_id=run_id, suite_id=before["suite_id"])
        with sync_playwright() as playwright:
            with trace_step(args.trace, "memory_eval_browser", BASE_URL, "launch Chromium") as row:
                row["run_id"] = run_id
                browser = playwright.chromium.launch(timeout=STARTUP_TIMEOUT_MS)
            try:
                after = run_variant(browser, args.trace, encoding, "aci")
            finally:
                browser.close()
        fields = ("suite_id", "passed", "total", "pass_rate", "steps", "tokens", "latency_ms")
        with trace_step(args.trace, "memory_eval_comparison", BASE_URL, "compare the same five scripted cases") as row:
            row.update(run_id=run_id, suite=SUITE, model_calls=0,
                       agent_loop={field: before[field] for field in fields},
                       recovery={field: after[field] for field in fields})
            if after["outcome"] != "pass":
                raise AssertionError("The Chapter 4 mini-eval has failing cases")


if __name__ == "__main__":
    main()
