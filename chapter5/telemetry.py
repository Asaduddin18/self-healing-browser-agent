"""OpenTelemetry GenAI-aligned local span tracer exporting hierarchical spans to JSONL."""

import json
import os
from contextlib import contextmanager
from pathlib import Path
from time import perf_counter, time_ns
from uuid import uuid4


class SpanRecord:
    """Mutable handle passed inside `with tracer.span(...) as span:`."""

    def __init__(self, trace_id: str, span_id: str, parent_span_id: str | None, name: str, attributes: dict):
        self.trace_id = trace_id
        self.span_id = span_id
        self.parent_span_id = parent_span_id
        self.name = name
        self.attributes = dict(attributes)
        self.status = "OK"
        self.error_type: str | None = None
        self.error_message: str | None = None

    def set_attribute(self, key: str, value):
        self.attributes[key] = value

    def set_attributes(self, mapping: dict):
        self.attributes.update(mapping)

    def mark_error(self, error_type: str, message: str):
        self.status = "ERROR"
        self.error_type = error_type
        self.error_message = message


class SpanTracer:
    """Writes parent/child OpenTelemetry GenAI spans to runs/<run_id>/spans.jsonl."""

    def __init__(self, path: Path, trace_id: str | None = None):
        self.path = Path(path)
        self.trace_id = trace_id or uuid4().hex
        self._stack: list[str] = []

    def _append(self, record: dict):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(line)
            handle.flush()
            os.fsync(handle.fileno())

    @contextmanager
    def span(self, name: str, *, attributes: dict | None = None):
        span_id = uuid4().hex[:16]
        parent_span_id = self._stack[-1] if self._stack else None
        record = SpanRecord(self.trace_id, span_id, parent_span_id, name, attributes or {})
        self._stack.append(span_id)
        start_ns = time_ns()
        started = perf_counter()
        try:
            yield record
        except BaseException as error:
            record.mark_error(type(error).__name__, str(error))
            raise
        finally:
            duration_ms = round((perf_counter() - started) * 1000, 3)
            end_ns = time_ns()
            self._stack.pop()
            payload = {
                "trace_id": record.trace_id,
                "span_id": record.span_id,
                "parent_span_id": record.parent_span_id,
                "name": record.name,
                "start_time_ns": start_ns,
                "end_time_ns": end_ns,
                "duration_ms": duration_ms,
                "status": record.status,
                "attributes": record.attributes,
            }
            if record.error_type:
                payload["error_type"] = record.error_type
                payload["error_message"] = record.error_message
            self._append(payload)


def load_spans(path: Path) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def summarize_spans(spans: list[dict]) -> dict:
    """Validate hierarchy and aggregate OpenTelemetry GenAI token & latency totals."""
    span_ids = {s["span_id"] for s in spans}
    orphans = [s["span_id"] for s in spans if s["parent_span_id"] and s["parent_span_id"] not in span_ids]
    input_tokens = sum(int(s["attributes"].get("gen_ai.usage.input_tokens", 0)) for s in spans)
    output_tokens = sum(int(s["attributes"].get("gen_ai.usage.output_tokens", 0)) for s in spans)
    errors = [s["name"] for s in spans if s["status"] == "ERROR"]
    root = next((s for s in spans if s["parent_span_id"] is None), None)
    return {
        "span_count": len(spans),
        "orphan_count": len(orphans),
        "root_name": root["name"] if root else None,
        "root_duration_ms": root["duration_ms"] if root else 0.0,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "error_spans": errors,
    }
