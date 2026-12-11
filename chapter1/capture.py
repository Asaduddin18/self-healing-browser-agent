"""Capture the browser state around each testbed action."""

import json
from itertools import count
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from .metrics import append_record

SCREENSHOT_TIMEOUT_MS = 2_000


def chromium_ax_tree(page):
    session = page.context.new_cdp_session(page)
    try:
        return session.send("Accessibility.getFullAXTree")
    finally:
        session.detach()


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


def snapshot(page, directory, trace_root):
    artifacts = {}
    url = page.url
    writes = {
        "screenshot.png": lambda path: page.screenshot(path=path, timeout=SCREENSHOT_TIMEOUT_MS),
        "dom.html": lambda path: path.write_text(page.content(), encoding="utf-8"),
        "a11y_tree.json": lambda path: write_json(path, chromium_ax_tree(page)),
        "storage_state.json": lambda path: write_json(path, page.context.storage_state()),
    }
    for name, write in writes.items():
        path = directory / name
        try:
            directory.mkdir(parents=True, exist_ok=True)
            write(path)
            artifacts[name] = {"path": str(path.relative_to(trace_root)), "bytes": path.stat().st_size}
        except Exception as error:
            artifacts[name] = {"error_type": type(error).__name__, "error": str(error)}
    return {"url": url, "artifacts": artifacts}


class CaptureRun:
    def __init__(self, trace_path: Path):
        self.trace_path = trace_path
        self.run_id = uuid4().hex
        self.steps = count(1)
        self.has_capture_errors = False

    def stepAndCapture(self, page, step, action, execute, *, capture_result_page=False):
        step_number = next(self.steps)
        root = self.trace_path.parent
        directory = root / "captures" / self.run_id / f"{step_number:03d}-{step}"
        record = {
            "kind": "browser_action", "run_id": self.run_id, "step_number": step_number,
            "step": step, "url": page.url, "action": action, "tokens": 0,
        }
        before_started = perf_counter()
        record["before"] = snapshot(page, directory / "before", root)
        started = perf_counter()
        original_error = None
        result = None
        try:
            result = execute()
        except BaseException as error:
            original_error = error
            record.update(outcome="fail", error_type=type(error).__name__, error=str(error))
            raise
        else:
            record["outcome"] = "pass"
            return result
        finally:
            finished = perf_counter()
            record["latency_ms"] = round((finished - started) * 1000, 3)
            try:
                target = result if capture_result_page and original_error is None else page
                record["after"] = snapshot(target, directory / "after", root)
            except Exception as error:
                record["after"] = {"artifacts": {"snapshot": {"error_type": type(error).__name__, "error": str(error)}}}
            record["capture_latency_ms"] = round((started - before_started + perf_counter() - finished) * 1000, 3)
            capture_failed = any(
                "error" in artifact
                for when in ("before", "after")
                for artifact in record[when]["artifacts"].values()
            )
            record["capture_outcome"] = "fail" if capture_failed else "pass"
            try:
                status_path = directory / "status.json"
                record["status_path"] = str(status_path.relative_to(root))
                write_json(status_path, record)
            except OSError as error:
                record["capture_outcome"] = "fail"
                record["status_error"] = str(error)
                record.pop("status_path", None)
            self.has_capture_errors |= record["capture_outcome"] == "fail"
            try:
                append_record(self.trace_path, record)
            except OSError as error:
                if original_error is None:
                    raise
                original_error.add_note(f"Could not append the action trace: {error}")
