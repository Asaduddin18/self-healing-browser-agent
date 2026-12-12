"""Append one JSONL record per measured browser step."""

import json
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from time import perf_counter

_collector = ContextVar("trace_collector", default=None)


@contextmanager
def collect_steps():
    records = []
    token = _collector.set(records)
    try:
        yield records
    finally:
        _collector.reset(token)


def append_record(path: Path, record):
    line = json.dumps(record, ensure_ascii=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as trace:
        trace.write(line)
    records = _collector.get()
    if records is not None:
        records.append(record.copy())
    print(line, end="", flush=True)


@contextmanager
def trace_step(path: Path, step: str, url: str, action: str, *, tokens: int = 0):
    record = {"step": step, "tokens": tokens, "url": url, "action": action}
    started = perf_counter()
    try:
        yield record
    except BaseException as error:
        record.update(outcome="fail", error_type=type(error).__name__, error=str(error))
        raise
    else:
        record["outcome"] = "pass"
    finally:
        record["latency_ms"] = round((perf_counter() - started) * 1000, 3)
        append_record(path, record)
