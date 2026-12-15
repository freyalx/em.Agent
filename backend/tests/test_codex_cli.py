"""The test suite never contacts a model or uses a real CLI account."""

import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from app.core.config import Settings
from app.integrations.llm import codex_cli
from app.integrations.llm.client import ModelUnavailable, complete
from app.main import create_app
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
    monkeypatch.setenv("DATABASE_URL", "not-for-cli")
    monkeypatch.setenv("EM_LLM_KEY", "not-for-cli")
    data = {"question": "中文; $(never-run)"}

    def fake(args, **kwargs):
        assert args[-1] == "-" and args[1] == "exec"
        assert "http-only" not in args and data["question"] not in args
        assert "read-only" in args and "shell_tool" in args and "--ephemeral" in args
        assert not kwargs["shell"] and not list(Path(kwargs["cwd"]).iterdir())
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
