"""Exercise per-user routing through real cookies, database and loopback HTTP."""

import json
import secrets
import subprocess
import sys
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
import test_workspace
from app.integrations.llm.client import complete
from app.integrations.llm.codex_cli import _command
from app.integrations.llm.runtime import codex_name, endpoint, resolve_settings
from fastapi.testclient import TestClient
from test_workspace import (
    ask,
    chat,
    credentials,
    model,
    ok,
    project,
    upload,
)

client = test_workspace.client
PATH = "me/model"
TIERS = {
    "gpt": (
        "medium",
        ["low", "medium", "high", "xhigh", "max", "ultra"],
        ["轻度", "中", "高", "极高", "Max", "Ultra"],
    ),
    "gemini": (
        "medium",
        ["low", "medium", "high", "xhigh"],
        ["Low", "Medium", "High", "Extra High"],
    ),
    "claude": (
        "medium",
        ["low", "medium", "high", "xhigh", "max"],
        ["Low", "Medium", "High", "Extra High", "Max"],
    ),
    "deepseek": ("high", ["none", "low", "high", "max"], ["关闭", "低", "高", "Max"]),
    "qwen": (
        "high",
        ["none", "low", "medium", "high", "xhigh"],
        ["关闭", "低", "中", "高", "极高"],
    ),
    "custom": (
        "auto",
        ["auto", "low", "medium", "high", "xhigh"],
        ["默认", "低", "中", "高", "极高"],
    ),
}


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
            calls.append((self.path, data))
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
            yield (
                {
                    "mode": "http",
                    "family": "custom",
                    "model": "trial",
                    "api_key": key,
                    "api_url": f"http://127.0.0.1:{server.server_port}/v1",
                },
                calls,
            )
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
    assert view["display_name"] == "离线模式"
    assert [(p["family"], p["models"]) for p in view["presets"]] == [
        (
            "qwen",
            [
                "qwen4-max",
                "qwen4-35b-a3b",
                "qwen3.8-max",
                "qwen3.8-flash",
                "qwen3.7-max",
            ],
        ),
        (
            "deepseek",
            [
                "deepseek-v4-pro",
                "deepseek-flash",
                "deepseek-v4-flash",
                "deepseek-v3.2",
                "deepseek-v3.1",
            ],
        ),
        (
            "gpt",
            [
                "gpt-6.3-astra",
                "gpt-6.2-astra",
                "gpt-6.2-sol",
                "gpt-6.1-terra",
                "gpt-6.1-sol",
                "gpt-6-astra",
                "gpt-6-sol",
                "gpt-6-luna",
                "gpt-5.6-luna",
            ],
        ),
        (
            "gemini",
            ["gemini-4-neon", "gemini-4-carbon", "gemini-helium", "gemini-4-hydrogen"],
        ),
        ("claude", ["claude-opus-5-6", "claude-sonnet-5-6"]),
        ("custom", []),
    ]
    assert view["reasoning_effort"] == "auto" and not view["has_override"]
    for preset in view["presets"]:
        default, values, labels = TIERS[preset["family"]]
        assert preset["default_effort"] == default
        efforts = preset["effort_options"]
        assert [item["value"] for item in efforts] == values
        assert [item["label"] for item in efforts] == labels
        assert [item["short"] for item in efforts] == labels
        assert all(item["hint"].strip() for item in efforts)
        assert [item["id"] for item in preset["model_options"]] == preset["models"]
        assert all(item["label"] for item in preset["model_options"])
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
    state.settings = cfg
    view = ok(c.get(PATH))
    assert view["model"] == codex_name(cfg) == "GPT · Codex 默认"
    assert view["display_name"] == "GPT-6.3 Astra"
    assert "--model" not in _command(cfg)
    file = tmp_path / "config.toml"
    file.write_text('[profile]\nmodel = "nested"\n')
    assert codex_name(cfg) == "GPT · Codex 默认"
    assert "--model" not in _command(cfg)
    file.write_text('model = "from-config" # default\n[profile]\nmodel="nested"\n')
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
            json={
                "mode": "http",
                "family": "qwen",
                "api_url": "https://example.org/v1",
                "model": "other",
            },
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
    assert [(url, data["model"], data["stream"]) for url, data in calls] == [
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


def test_http_model_display_name(client):
    project(client)
    body = {
        "mode": "http",
        "family": "deepseek",
        "api_url": "https://example.org/v1",
        "api_key": secrets.token_hex(20),
    }
    for model_id, label in [
        ("deepseek-v4-pro", "DeepSeek-V4 Pro"),
        ("my-custom-model", "my-custom-model"),
    ]:
        view = ok(client.put(PATH, json=body | {"model": model_id}))
        assert view["model"] == model_id
        assert view["display_name"] == label
        assert view == ok(client.get(PATH))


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


def test_unsupported_efforts_do_not_probe_or_change_selection(client, wire):
    project(client)
    body, calls = wire
    assert (
        client.put(PATH, json=body | {"reasoning_effort": "invalid"}).status_code == 422
    )
    for family, (_, values, _) in TIERS.items():
        for effort in {"none", "medium", "xhigh", "max", "ultra"} - set(values):
            request = body | {"family": family, "reasoning_effort": effort}
            for response in (
                client.post(PATH + "/test", json=request),
                client.put(PATH, json=request),
            ):
                assert response.status_code == 422
                assert response.json()["message"] == "当前厂商不支持该推理强度"
    assert not calls
    assert ok(client.get(PATH))["provider"] == "offline"


def test_server_http_effort_uses_displayed_family(client, wire):
    project(client)
    body, calls = wire
    state = client.app.state
    for model, family in [("qwen4-max", "qwen"), ("deepseek-v4-pro", "deepseek")]:
        state.settings = replace(
            state.settings,
            llm_provider="http",
            llm_url=body["api_url"] + "/chat/completions",
            llm_key=body["api_key"],
            llm_model=model,
            llm_reasoning_effort="none",
        )
        assert ok(client.get(PATH))["family"] == family
        assert list(complete(state.settings, "test", {})) == ["OK"]
        data = calls[-1][1]
        if family == "qwen":
            assert data["enable_thinking"] is False and "reasoning_effort" not in data
        else:
            assert data["thinking"] == {"type": "disabled"}
            assert data["reasoning_effort"] == "none"


def test_http_reasoning_effort(client, wire, monkeypatch):
    project(client)
    uid = ok(client.get("me"))["user_id"]
    body, calls = wire
    fields = {"reasoning_effort", "thinking", "enable_thinking", "output_config"}
    for family, (_, values, _) in TIERS.items():
        request = body | {"family": family, "model": family + "-trial"}
        assert (
            ok(client.post(PATH + "/test", json=request))["reasoning_effort"] == "auto"
        )
        assert not fields.intersection(calls[-1][1])
        for effort in values:
            request["reasoning_effort"] = effort
            probe = ok(client.post(PATH + "/test", json=request))
            assert probe["ok"] and probe["model"] == request["model"]
            assert probe["reasoning_effort"] == effort
            data = calls[-1][1]
            assert data["model"] == request["model"]
            expected = {"reasoning_effort": effort}
            if effort == "auto":
                expected = {}
            elif family == "claude":
                expected = {"output_config": {"effort": effort}}
            elif family == "deepseek":
                expected["thinking"] = {
                    "type": "disabled" if effort == "none" else "enabled"
                }
            elif family == "qwen":
                expected = (
                    {"enable_thinking": False}
                    if effort == "none"
                    else {"enable_thinking": True, "reasoning_effort": effort}
                )
            assert {k: data[k] for k in fields.intersection(data)} == expected
        view = ok(client.put(PATH, json=request))
        assert view["reasoning_effort"] == values[-1] and view["has_override"]
        assert view["model"] == request["model"] and view == ok(client.get(PATH))
        cfg = resolve_settings(client.app.state, uid)
        assert cfg.llm_reasoning_effort == values[-1]
        monkeypatch.delenv("EM_REVIEW_REASONING_EFFORT", raising=False)
        assert list(complete(cfg, "review", {}, choice=True)) == ["OK"]
        assert calls[-1][1]["max_tokens"] == 384
        assert not fields.intersection(calls[-1][1])
        monkeypatch.setenv("EM_REVIEW_REASONING_EFFORT", "low")
        assert list(complete(cfg, "review", {}, choice=True)) == ["OK"]
        choice = calls[-1][1]
        expected = {} if family == "claude" else {"reasoning_effort": "low"}
        assert {k: choice[k] for k in fields.intersection(choice)} == expected
    assert ok(client.put(PATH, json={"mode": "default"}))["reasoning_effort"] == "auto"


def test_local_selection_and_probe(client, monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    (tmp_path / "config.toml").write_text('model_reasoning_effort = "medium"')
    state = client.app.state
    state.settings = replace(
        state.settings,
        llm_provider="codex_cli",
        codex_model="local",
        codex_bin=sys.executable,
    )
    c = TestClient(
        client.app, base_url="http://127.0.0.1/api/v1/", client=("127.0.0.1", 1234)
    )
    project(c)
    initial = ok(c.get(PATH))
    assert initial["reasoning_effort"] == "medium"
    commands = []

    def fake(args, **kwargs):
        commands.append(args)
        return subprocess.CompletedProcess(args, 0, stdout=b"OK")

    monkeypatch.setattr(subprocess, "run", fake)
    invalid = {"mode": "codex_cli", "family": "qwen", "reasoning_effort": "none"}
    assert c.put(PATH, json=invalid).status_code == 422
    assert c.post(PATH + "/test", json=invalid).status_code == 422
    assert not commands
    body = {"mode": "codex_cli", "model": "gpt-6-sol", "reasoning_effort": "high"}
    result = ok(c.post(PATH + "/test", json=body))
    assert (
        result["ok"]
        and result["reasoning_effort"] == "high"
        and result["model"] == "gpt-6-sol"
    )
    assert commands[0][-5:] == [
        "--model",
        "gpt-6-sol",
        "-c",
        'model_reasoning_effort="high"',
        "-",
    ]
    assert ok(c.get(PATH)) == initial
    view = ok(c.put(PATH, json=body))
    assert view["reasoning_effort"] == "high" and view["model"] == body["model"]
    assert view["display_name"] == "GPT-6 Sol"
    assert ok(c.get(PATH)) == view
    effort_only = ok(c.put(PATH, json={"mode": "codex_cli", "reasoning_effort": "low"}))
    assert effort_only["model"] == "local" and effort_only["has_override"]
    assert ok(c.put(PATH, json={"mode": "default"})) == initial
