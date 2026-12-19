"""Standalone local Browser Agent Trace Viewer API and HTTP server."""

import argparse
import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .checkpoint import CheckpointStore
from .diff import diff_runs
from .replay import RemoteSideEffectWarning, prepare_branch
from .takeover import TakeoverGate
from .telemetry import load_spans, summarize_spans

ALLOWED_IMAGE_FILES = {"screenshot.png", "annotated.png"}


class ViewerAPI:
    """Pure-Python data layer behind the Trace Viewer HTTP endpoints."""

    def __init__(self, runs_root: Path, *, takeover_gate: TakeoverGate | None = None):
        self.runs_root = Path(runs_root)
        self.takeover_gate = takeover_gate or TakeoverGate()

    def list_runs(self) -> list[dict]:
        if not self.runs_root.exists():
            return []
        items = []
        for entry in sorted(self.runs_root.iterdir(), reverse=True):
            if not entry.is_dir() or not (entry / "run.json").exists():
                continue
            store = CheckpointStore(self.runs_root, run_id=entry.name)
            meta = json.loads(store.meta_path.read_text(encoding="utf-8"))
            turns = store.list_turns()
            final_verdict = store.load_turn(turns[-1])["verify_verdict"] if turns else "empty"
            summary = summarize_spans(load_spans(store.run_dir / "spans.jsonl"))
            items.append({
                "run_id": entry.name,
                "created_at": meta.get("created_at"),
                "parent_run_id": meta.get("parent_run_id"),
                "forked_from_step": meta.get("forked_from_step"),
                "turn_count": len(turns),
                "final_verdict": final_verdict,
                "input_tokens": summary["input_tokens"],
                "output_tokens": summary["output_tokens"],
                "duration_ms": summary["root_duration_ms"],
                "effects": store.ledger.effects,
            })
        items.sort(key=lambda r: r.get("created_at") or "", reverse=True)
        return items

    def get_run(self, run_id: str) -> dict:
        store = CheckpointStore(self.runs_root, run_id=run_id)
        if not store.meta_path.exists():
            raise FileNotFoundError(run_id)
        meta = json.loads(store.meta_path.read_text(encoding="utf-8"))
        turns = []
        for step in store.list_turns():
            cp = store.load_turn(step)
            step_dir = store.step_dir(step)
            mark_map_path = step_dir / "mark_map.json"
            cp["mark_map"] = json.loads(mark_map_path.read_text(encoding="utf-8")) if mark_map_path.exists() else None
            cp["has_annotated"] = (step_dir / "annotated.png").exists()
            cp["screenshot_url"] = f"/api/runs/{run_id}/steps/{step}/file/screenshot.png"
            cp["annotated_url"] = f"/api/runs/{run_id}/steps/{step}/file/annotated.png" if cp["has_annotated"] else None
            cp.pop("storage_state_path", None)
            turns.append(cp)
        spans = load_spans(store.run_dir / "spans.jsonl")
        return {
            "meta": meta,
            "turns": turns,
            "ledger": store.ledger.records,
            "effects": store.ledger.effects,
            "spans": spans,
            "span_summary": summarize_spans(spans),
        }

    def get_step_image(self, run_id: str, step: int, filename: str) -> bytes:
        if filename not in ALLOWED_IMAGE_FILES:
            raise PermissionError(f"File not allowed: {filename}")
        store = CheckpointStore(self.runs_root, run_id=run_id)
        target = store.step_dir(step) / filename
        if not target.exists():
            raise FileNotFoundError(str(target))
        return target.read_bytes()

    def diff(self, run_a: str, run_b: str) -> dict:
        return diff_runs(self.runs_root, run_a, run_b)

    def replay(self, payload: dict) -> tuple[int, dict]:
        try:
            branch = prepare_branch(
                self.runs_root,
                payload["run_id"],
                int(payload["from_step"]),
                allow_remote_replay=bool(payload.get("allow_remote_replay", False)),
                prompt_override=payload.get("prompt_override"),
                model_override=payload.get("model_override"),
            )
        except RemoteSideEffectWarning as warning:
            return HTTPStatus.CONFLICT, {
                "error": "remote_side_effect_warning",
                "message": str(warning),
                "effects": warning.effects,
            }
        return HTTPStatus.OK, {
            "branch_id": branch.store.run_id,
            "parent_run_id": payload["run_id"],
            "from_step": int(payload["from_step"]),
            "next_step": branch.next_step,
            "prior_effects": branch.prior_effects,
        }


def make_handler(api: ViewerAPI):
    html_bytes = Path(__file__).with_name("viewer.html").read_bytes()

    class ViewerHandler(BaseHTTPRequestHandler):
        def _send(self, status: int, content_type: str, body: bytes):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, status: int, payload):
            self._send(status, "application/json; charset=utf-8", json.dumps(payload).encode("utf-8"))

        def do_GET(self):
            parsed = urlparse(self.path)
            parts = [p for p in parsed.path.split("/") if p]
            try:
                if parsed.path in ("/", "/index.html"):
                    self._send(HTTPStatus.OK, "text/html; charset=utf-8", html_bytes)
                elif parts == ["api", "runs"]:
                    self._send_json(HTTPStatus.OK, {"runs": api.list_runs()})
                elif len(parts) == 3 and parts[:2] == ["api", "runs"]:
                    self._send_json(HTTPStatus.OK, api.get_run(parts[2]))
                elif len(parts) == 7 and parts[:2] == ["api", "runs"] and parts[3] == "steps" and parts[5] == "file":
                    data = api.get_step_image(parts[2], int(parts[4]), parts[6])
                    self._send(HTTPStatus.OK, "image/png", data)
                elif parts == ["api", "diff"]:
                    qs = parse_qs(parsed.query)
                    run_a, run_b = qs.get("a", [""])[0], qs.get("b", [""])[0]
                    if not run_a or not run_b:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Provide ?a=<run_a>&b=<run_b>"})
                    else:
                        self._send_json(HTTPStatus.OK, api.diff(run_a, run_b))
                elif parts == ["api", "takeover"]:
                    self._send_json(HTTPStatus.OK, api.takeover_gate.status())
                else:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            except FileNotFoundError as error:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": str(error)})
            except PermissionError as error:
                self._send_json(HTTPStatus.FORBIDDEN, {"error": str(error)})

        def do_POST(self):
            path = urlparse(self.path).path
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            try:
                if path == "/api/replay":
                    status, body = api.replay(payload)
                    self._send_json(status, body)
                elif path == "/api/takeover/input":
                    self._send_json(HTTPStatus.OK, api.takeover_gate.handle_input(payload))
                elif path == "/api/takeover/resume":
                    self._send_json(HTTPStatus.OK, api.takeover_gate.complete_resume(payload.get("note", "")))
                else:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            except (RuntimeError, ValueError) as error:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})

        def log_message(self, *_args):
            pass

    return ViewerHandler


def main():
    parser = argparse.ArgumentParser(description="Start the local Browser Agent Trace Viewer.")
    parser.add_argument("--runs-root", default=str(Path(__file__).resolve().parents[1] / "outputs" / "runs"))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8780)
    args = parser.parse_args()

    api = ViewerAPI(Path(args.runs_root))
    server = ThreadingHTTPServer((args.host, args.port), make_handler(api))
    print(f"Browser Agent Trace Viewer running at http://{args.host}:{args.port} (runs={args.runs_root})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
