"""Exercise per-user routing through real cookies, database and loopback HTTP."""

import json
import secrets
import sys
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from app.integrations.llm.codex_cli import _command
from app.integrations.llm.runtime import codex_name, endpoint, resolve_settings
from test_workspace import (  # noqa: F401
    ask,
    chat,
    client,
    credentials,
    model,
    ok,
    project,
    upload,
)

PATH = "me/model"


@pytest.fixture
def wire(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    key = secrets.token_hex(20)
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            native = self.path == "/v1/messages"
            if native:
                assert self.headers["anthropic-version"] == "2023-06-01"
                assert data["system"] and data["max_tokens"] > 0
                assert data["messages"][0]["role"] == "user"
                supplied = self.headers["x-api-key"]
            else:
                assert self.path == "/v1/chat/completions"
                assert data["messages"][0]["role"] == "system"
                supplied = self.headers["Authorization"].removeprefix("Bearer ")
            if supplied != key:
                self.send_response(401)
                self.end_headers()
                self.wfile.write(supplied.encode())
                return
            facts = json.loads(data["messages"][-1]["content"])
            calls.append((self.path, data["model"], data["stream"]))
            self.send_response(200)
            self.send_header(
                "Content-Type",
                "text/event-stream" if data["stream"] else "application/json",
            )
            self.end_headers()
            if not data["stream"]:
                content = (
                    json.dumps(model({"id": facts["sources"][0]["document_id"]}))
                    if "schema" in facts
                    else "OK"
                )
                result = (
                    {"content": [{"type": "text", "text": content}]}
                    if native
                    else {"choices": [{"message": {"content": content}}]}
                )
                self.wfile.write(json.dumps(result).encode())
                return
            chunks = [key[:5], key[5:]] if data["model"] == "echo" else ["联调", "成功"]
            for chunk in chunks:
                event = (
                    {
                        "type": "content_block_delta",
                        "delta": {"type": "text_delta", "text": chunk},
                    }
                    if native
                    else {"choices": [{"delta": {"content": chunk}}]}
                )
                self.wfile.write(("data: " + json.dumps(event) + "\n\n").encode())
            self.wfile.write(
                b'data: {"type":"message_stop"}\n\n' if native else b"data: [DONE]\n\n"
            )

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield dict(
                mode="http",
                family="custom",
                model="trial",
                api_key=key,
                api_url=f"http://127.0.0.1:{server.server_port}/v1",
            ), calls
        finally:
            server.shutdown()
            thread.join()


def test_default_model(client, monkeypatch, tmp_path):
    c = client
    assert c.get(PATH).status_code == 401
    assert c.put(PATH, json={"mode": "default"}).status_code == 401
    assert c.post(PATH + "/test").status_code == 401
    project(c)
    view = ok(c.get(PATH))
    assert view["provider"] == "offline" and not view["codex_available"]
    assert [(p["family"], p["models"]) for p in view["presets"]] == [
        ("qwen", ["qwen4-max", "qwen4-35b-a3b"]),
        ("deepseek", ["deepseek-v4-pro", "deepseek-flash"]),
        ("gpt", ["gpt-6.3-astra", "gpt-6.2-sol"]),
        ("gemini", ["gemini-4-neon", "gemini-4-carbon"]),
        ("claude", ["claude-opus-5-6", "claude-sonnet-5-6"]),
        ("custom", []),
    ]
    for preset in view["presets"]:
        models = preset["models"]
        assert preset["default_model"] == (models[0] if models else "")
    assert c.put(PATH, json={"mode": "codex_cli"}).status_code == 403
    state = c.app.state
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    cfg = replace(
        state.settings,
        llm_provider="codex_cli",
        codex_model="",
        codex_bin=sys.executable,
    )
    file = tmp_path / "config.toml"
    file.write_text('[profile]\nmodel = "nested"\n')
    assert codex_name(cfg) == "GPT · Codex 默认"
    assert "--model" not in _command(cfg)
    file.write_text('model = "from-config" # default\n[profile]\nmodel="nested"\n')
    state.settings = cfg
    assert ok(c.get(PATH))["model"] == "from-config"
    assert _command(cfg)[-3:] == ["--model", "from-config", "-"]
    assert codex_name(replace(cfg, codex_model="explicit")) == "explicit"
    assert c.put(PATH, json={"mode": "codex_cli"}).status_code == 403
    state.settings = replace(
        cfg,
        llm_provider="http",
        llm_url="https://example.org/v1?token=hidden",
        llm_key="hidden",
        llm_model="qwen4-max",
    )
    assert "hidden" not in c.get(PATH).text
    assert ok(c.get(PATH))["source"] == "server_http"
    assert (
        c.put(
            PATH,
            json=dict(
                mode="http",
                family="qwen",
                api_url="https://example.org/v1",
                model="other",
            ),
        ).status_code
        == 422
    )


@pytest.mark.parametrize(
    "family,path",
    [
        ("deepseek", "/v1/chat/completions"),
        ("claude", "/v1/messages"),
        ("claude", "/v1/chat/completions"),
    ],
)
def test_isolated_switch(client, wire, family, path, caplog):
    c = client
    p = project(c)
    uid = ok(c.get("me"))["user_id"]
    doc = upload(c, p)
    body, calls = wire
    body["family"] = family
    if family == "claude" and path.endswith("/completions"):
        body["api_url"] += "/chat/completions"
    key = body["api_key"]
    view = ok(c.put(PATH, json=body))
    assert view["key_hint"] == "••••" + key[-4:] and view["api_url"].endswith(path)
    assert view == ok(c.get(PATH)) and key not in json.dumps(view)
    assert key not in repr(c.app.state.model_overrides)
    assert key not in repr(resolve_settings(c.app.state, uid))
    result = ok(c.post(PATH + "/test"))
    assert result["ok"] and result["latency_ms"] >= 0
    body.update(api_key="", model="other")
    assert ok(c.put(PATH, json=body))["model"] == "other"
    draft = ok(
        c.post(p + "/models", json={"extract": True, "document_ids": [doc["id"]]})
    )
    assert not draft["issues"] and draft["content"]["roles"][0]["id"] == "finance"
    assert "联调成功" in ask(c, chat(c, p), 1)["text"]
    assert calls == [
        (path, "trial", False),
        (path, "other", False),
        (path, "other", True),
    ]
    token = c.cookies["em_session"]
    c.cookies.clear()
    ok(c.post("auth/register", json=credentials | {"email": "second@example.org"}))
    b = "projects/" + ok(c.post("projects", json={"name": "乙的项目"}))["id"]
    assert ok(c.get(PATH))["provider"] == "offline"
    assert c.put(PATH, json=body).status_code == 422
    assert "离线" in ask(c, chat(c, b), 1)["text"] and len(calls) == 3
    assert c.post("auth/logout").status_code == 204
    c.cookies.set("em_session", token, domain="testserver.local", path="/")
    assert ok(c.get(PATH))["model"] == "other"
    assert c.post("auth/logout").status_code == 204
    assert not c.app.state.model_overrides
    ok(c.post("auth/login", json=credentials))
    assert ok(c.get(PATH))["source"] == "offline"
    assert key not in caplog.text


def test_probe_validation_and_reset(client, wire, caplog):
    c = client
    p = project(c)
    body, calls = wire
    key = body["api_key"]
    for url in [
        "file:///etc/passwd",
        "http://example.org",
        "http://localhost@example.org",
        "https://169.254.169.254/",
        "https://[fe80::1]",
        "https://metadata.google.internal",
        "https://user:pass@example.org/",
        "https://example.org/v1?key=" + key,
    ]:
        response = c.post(PATH + "/test", json=body | {"api_url": url})
        assert response.status_code == 422 and key not in response.text
    assert not calls
    assert ok(c.post(PATH + "/test", json=body))["ok"]
    assert ok(c.get(PATH))["source"] == "offline"
    bad = secrets.token_hex(16)
    result = ok(c.post(PATH + "/test", json=body | {"api_key": bad}))
    assert not result["ok"] and bad not in json.dumps(result)
    ok(c.put(PATH, json=body | {"model": "echo"}))
    for changes in [{"family": "qwen"}, {"api_url": body["api_url"] + "/other"}]:
        assert c.put(PATH, json=body | {"api_key": ""} | changes).status_code == 422
    messages = chat(c, p)
    reply = ok(c.post(messages, json={"client_id": "echo", "step": 1, "text": "测试"}))
    stream = c.get(f"messages/{reply['reply_id']}/stream").text
    assert "event: error" in stream and key not in stream
    history = ok(c.get(messages))["items"]
    assert key not in json.dumps(history) and history[-1]["status"] == "error"
    assert ok(c.put(PATH, json={"mode": "default"}))["provider"] == "offline"
    assert not c.app.state.model_overrides
    assert bad not in caplog.text and key not in caplog.text


def test_base_urls():
    assert (
        endpoint("https://api.openai.com", "gpt")
        == "https://api.openai.com/v1/chat/completions"
    )
    assert (
        endpoint("https://api.deepseek.com/v1/", "deepseek")
        == "https://api.deepseek.com/v1/chat/completions"
    )
    assert (
        endpoint("https://api.anthropic.com", "claude")
        == "https://api.anthropic.com/v1/messages"
    )
