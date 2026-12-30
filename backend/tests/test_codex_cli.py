"""The test suite never contacts a model or uses a real CLI account."""

import subprocess
import sys
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from app.core.config import Settings
from app.integrations.llm import codex_cli
from app.integrations.llm.client import ModelUnavailable, complete
from app.main import create_app
from app.modules.assistant.generation import generate
from fastapi.testclient import TestClient


@pytest.fixture
def cfg():
    return Settings(
        llm_provider="codex_cli",
        codex_bin=sys.executable,
        codex_model="",
        llm_url="https://unused.invalid/",
        llm_model="http-only",
    )


def test_opt_in(cfg):
    assert replace(cfg, llm_provider="auto").provider == "http"
    assert replace(cfg, llm_provider="auto", llm_url="").provider == "offline"
    with pytest.raises(ValueError):
        create_app(replace(cfg, llm_provider="unknown"))
    with pytest.raises(ValueError):
        create_app(replace(cfg, llm_provider="http", llm_model=""))
    assert replace(cfg, llm_provider="offline").provider == "offline"


def test_codex_only_serves_local_requests(cfg):
    app = create_app(cfg)
    c = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 4567))
    assert c.get("/health").json()["llm_provider"] == "codex_cli"
    assert (
        c.get("/health", headers={"origin": "https://outside.invalid"}).status_code
        == 403
    )
    assert c.get("/health", headers={"x-forwarded-for": "192.0.2.1"}).status_code == 403
    remote = TestClient(app, base_url="http://127.0.0.1", client=("192.0.2.1", 4567))
    assert remote.get("/health").status_code == 403


def test_cli_isolation(cfg, monkeypatch):
    proxies = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")
    keys = (*proxies, *(key.lower() for key in proxies))
    for key in keys:
        monkeypatch.setenv(key, f"test-{key}")
    monkeypatch.setenv("DATABASE_URL", "not-for-cli")
    monkeypatch.setenv("EM_LLM_KEY", "not-for-cli")
    data = {"question": "中文; $(never-run)"}

    def fake(args, **kwargs):
        assert args[-1] == "-" and args[1] == "exec"
        assert "http-only" not in args and data["question"] not in args
        assert "read-only" in args and "shell_tool" in args and "--ephemeral" in args
        assert not kwargs["shell"] and not list(Path(kwargs["cwd"]).iterdir())
        assert all(kwargs["env"][key] == f"test-{key}" for key in keys)
        assert kwargs["capture_output"]
        assert "DATABASE_URL" not in kwargs["env"] and "EM_LLM_KEY" not in kwargs["env"]
        assert data["question"] in kwargs["input"].decode()
        return subprocess.CompletedProcess(args, 0, stdout="建议文本".encode())

    monkeypatch.setattr(codex_cli.subprocess, "run", fake)
    assert list(complete(cfg, "回答", data, stream=True)) == ["建议文本"]


@pytest.mark.parametrize("case", ["missing", "timeout", "exit", "empty"])
def test_cli_failure_never_falls_back_to_http(cfg, monkeypatch, case):
    if case == "missing":
        cfg = replace(cfg, codex_bin="missing-em-agent-binary")

    def fail(args, **kwargs):
        if case == "timeout":
            raise subprocess.TimeoutExpired(args, kwargs["timeout"])
        if case == "exit":
            raise subprocess.CalledProcessError(1, args, stderr=b"private")
        return subprocess.CompletedProcess(args, 0, stdout=b"")

    monkeypatch.setattr(codex_cli.subprocess, "run", fail)
    with pytest.raises(ModelUnavailable) as err:
        list(complete(cfg, "输入", {}))
    assert err.value.status_code == 503 and "private" not in str(err.value)
    assert deepcopy(err.value).body == err.value.body
    if case == "timeout":
        assert "超时" in err.value.body.message


@pytest.mark.parametrize(
    ("stderr", "reason"),
    [
        (b"usage_limit_reached", "额度"),
        (b"401 Unauthorized", "登录"),
        (b"error sending request", "连接失败"),
        (b"unknown", "调用失败"),
    ],
)
def test_safe_failure_message(stderr, reason):
    message = codex_cli._failure_message(stderr + b" private")
    assert reason in message and "private" not in message


@pytest.mark.parametrize("orchestrator", ["direct", "openjiuwen"])
def test_assistant_preserves_safe_cli_error(cfg, monkeypatch, orchestrator):
    if orchestrator == "openjiuwen":
        pytest.importorskip("openjiuwen")

    def fail(args, **kwargs):
        stderr = b"private: error sending request; workspace routing discovery failed"
        raise subprocess.CalledProcessError(1, args, stderr=stderr)

    monkeypatch.setattr(codex_cli.subprocess, "run", fail)
    reply = SimpleNamespace(context={}, text="")
    db = MagicMock()
    db.__enter__.return_value = db
    db.get.return_value = reply
    facts = {"page": 1, "topic": {}, "sources": []}
    settings = replace(cfg, orchestrator=orchestrator)
    generate(lambda: db, settings, "reply", "project", facts, None)
    assert reply.status == "error"
    assert "工作区路由发现失败" in reply.text and "private" not in reply.text
    db.add.assert_not_called()
    if orchestrator == "openjiuwen":
        assert reply.context["workflow"]["steps"][-1]["status"] == "failed"


def test_cli_effort_precedence(cfg, monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    monkeypatch.setenv("EM_LLM_REASONING_EFFORT", "unsupported")
    assert Settings().llm_reasoning_effort == "auto"
    for value in ("auto", "none", "low", "medium", "high", "xhigh", "max", "ultra"):
        monkeypatch.setenv("EM_LLM_REASONING_EFFORT", f" {value.upper()} ")
        assert Settings().llm_reasoning_effort == value
    cfg = replace(cfg, codex_model="gpt-6.3-astra", llm_reasoning_effort="auto")
    config = tmp_path / "config.toml"
    for text in [
        '[profile]\nmodel_reasoning_effort="xhigh"',
        'model_reasoning_effort="unsupported"',
        "model_reasoning_effort=",
    ]:
        config.write_text(text)
        args = codex_cli._command(cfg)
        assert args[-3:] == ["--model", "gpt-6.3-astra", "-"]
        assert not any("model_reasoning_effort" in arg for arg in args)
    config.write_text('model_reasoning_effort="low"')
    assert codex_cli._command(cfg)[-3:] == ["-c", 'model_reasoning_effort="low"', "-"]
    for effort in ("low", "medium", "high", "xhigh", "max", "ultra"):
        args = codex_cli._command(replace(cfg, llm_reasoning_effort=effort))
        assert args[-5:] == [
            "--model",
            "gpt-6.3-astra",
            "-c",
            f'model_reasoning_effort="{effort}"',
            "-",
        ]
