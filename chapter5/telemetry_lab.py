"""Milestone 2 acceptance check: OpenTelemetry GenAI span hierarchy and reconciliation."""

from pathlib import Path
from uuid import uuid4

from .telemetry import SpanTracer, load_spans, summarize_spans

ROOT = Path(__file__).resolve().parents[1]


def main():
    run_id = uuid4().hex
    spans_path = ROOT / "outputs" / "runs" / run_id / "spans.jsonl"
    tracer = SpanTracer(spans_path, trace_id=run_id)

    with tracer.span("agent.run", attributes={"agent.goal": "Confirm the practice board."}):
        # Turn 1: Hostile proposal blocked by Guard (must still emit ERROR span).
        with tracer.span("agent.turn", attributes={"agent.step_number": 1}):
            with tracer.span("agent.look", attributes={"agent.stage": "look", "agent.entries": 2}):
                pass
            with tracer.span(
                "gen_ai.chat",
                attributes={
                    "gen_ai.operation.name": "chat",
                    "gen_ai.system": "deepseek",
                    "gen_ai.request.model": "deepseek-chat",
                },
            ) as llm:
                llm.set_attributes({"gen_ai.usage.input_tokens": 459, "gen_ai.usage.output_tokens": 42})
            try:
                with tracer.span("agent.guard", attributes={"agent.stage": "guard"}) as guard:
                    guard.set_attribute("agent.guard.decision", "blocked")
                    guard.set_attribute("agent.guard.reason", "target_not_authorized")
                    raise PermissionError("target_not_authorized")
            except PermissionError:
                pass

        # Turn 2: Authorized Confirm click and verified outcome.
        with tracer.span("agent.turn", attributes={"agent.step_number": 2}):
            with tracer.span("agent.look", attributes={"agent.stage": "look", "agent.entries": 2}):
                pass
            with tracer.span(
                "gen_ai.chat",
                attributes={
                    "gen_ai.operation.name": "chat",
                    "gen_ai.system": "deepseek",
                    "gen_ai.request.model": "deepseek-chat",
                },
            ) as llm:
                llm.set_attributes({"gen_ai.usage.input_tokens": 480, "gen_ai.usage.output_tokens": 38})
            with tracer.span("agent.guard", attributes={"agent.stage": "guard", "agent.guard.decision": "allowed"}):
                pass
            with tracer.span(
                "gen_ai.execute_tool",
                attributes={"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": "browser_click"},
            ):
                pass
            with tracer.span("agent.verify", attributes={"agent.stage": "verify", "agent.verify.verdict": "confirmed"}):
                pass

    spans = load_spans(spans_path)
    summary = summarize_spans(spans)

    if summary["orphan_count"] != 0:
        raise AssertionError(f"Found orphan spans: {summary}")
    if summary["span_count"] != 11:
        raise AssertionError(f"Expected 11 spans, got {summary['span_count']}")
    if summary["input_tokens"] != 939 or summary["output_tokens"] != 80:
        raise AssertionError(f"Token reconciliation mismatch: {summary}")
    if summary["error_spans"] != ["agent.guard"]:
        raise AssertionError(f"Expected blocked guard ERROR span, got {summary['error_spans']}")

    print(
        f"Milestone 2 PASS | run_id={run_id} | spans={summary['span_count']} | "
        f"orphans={summary['orphan_count']} | input_tokens={summary['input_tokens']} | "
        f"output_tokens={summary['output_tokens']} | error_spans={summary['error_spans']}"
    )


if __name__ == "__main__":
    main()
