"""Local wire test. No external provider or user credentials required."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from app.integrations.llm.client import complete, ModelUnavailable
from app.modules.assistant.generation import parse_suggestion


def test_only_one_suggestion():
    raw = '{"kind":"edit_topic","reason":"按制度整理","value":{"scenario":"预约"}}'
    assert parse_suggestion(raw) == parse_suggestion(
        "```json\n" + raw + "\n```\n</suggestion>"
    )
    with pytest.raises(ValidationError):
        parse_suggestion(raw + raw)


def test_chat_http_json_sse_and_incomplete_response(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, self.headers["Authorization"], data["model"]))
            case = json.loads(data["messages"][1]["content"])["case"]
            self.send_response(200)
            self.send_header(
                "Content-Type",
                "text/event-stream" if data["stream"] else "application/json",
            )
            self.end_headers()
            if not data["stream"]:
                self.wfile.write(
                    json.dumps(
                        {
                            "choices": [
                                {
                                    "message": {
                                        "content": "模型" if case == "ok" else None
                                    }
                                }
                            ]
                        }
                    ).encode()
                )
                return
            if case != "empty":
                for text in ["当前", "筛选"]:
                    event = {"choices": [{"delta": {"content": text}}]}
                    self.wfile.write(
                        (
                            "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
                        ).encode()
                    )
            if case != "truncated":
                self.wfile.write(b"data: [DONE]\n\n")

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            cfg = SimpleNamespace(
                provider="http",
                llm_url=f"http://127.0.0.1:{server.server_port}/chat/completions",
                llm_model="test",
                llm_key="local-only",
            )
            assert list(complete(cfg, "test", {"case": "ok"})) == ["模型"]
            assert list(complete(cfg, "test", {"case": "ok"}, stream=True)) == [
                "当前",
                "筛选",
            ]
            for stream, case in [
                (False, "missing"),
                (True, "truncated"),
                (True, "empty"),
            ]:
                with pytest.raises(ModelUnavailable):
                    list(complete(cfg, "test", {"case": case}, stream=stream))
            assert seen == [("/chat/completions", "Bearer local-only", "test")] * 5
        finally:
            server.shutdown()
            thread.join()
