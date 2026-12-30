"""Disposable in-process workspace shared by the opt-in checks."""

import os
import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]


@contextmanager
def workspace(provider, engine="mock"):
    with TemporaryDirectory(prefix="em-check-") as tmp:
        env = {
            "DATABASE_URL": "sqlite:///" + (Path(tmp) / "check.db").as_posix(),
            "EM_STORAGE": str(Path(tmp) / "files"),
            "EM_ENGINE": engine,
            "EM_LLM_PROVIDER": provider,
            "EM_ORCHESTRATOR": "openjiuwen",
            "EM_SECURE_COOKIE": "0",
            "EM_RECOVER_LOCAL_RUNS": "0",
        }
        with patch.dict(os.environ, env):
            from app.core.config import Settings
            from app.main import create_app

            command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
            with TestClient(
                create_app(Settings()),
                base_url="http://127.0.0.1/api/v1/",
                client=("127.0.0.1", 41000),
            ) as client:
                yield client


def ok(response):
    if not response.is_success:
        raise RuntimeError(
            f"HTTP {response.status_code} on {response.request.method} {response.request.url.path}"
        )
    return response.json()


def ask(c, chat, step, text, **kwargs):
    payload = {"client_id": uuid4().hex, "text": text, "step": step, **kwargs}
    key = ok(c.post(chat, json=payload))["reply_id"]
    stream = c.get(f"messages/{key}/stream")
    reply = next(r for r in ok(c.get(chat))["items"] if r["id"] == key)
    if reply["status"] != "done" or not all(
        "event: " + kind in stream.text for kind in ("workflow", "done")
    ):
        raise RuntimeError("助手未完成工作流")
    trace = reply["context"]["workflow"]
    if (
        trace["provider"] != "openJiuwen"
        or not trace["steps"]
        or any(s["status"] != "done" for s in trace["steps"])
    ):
        raise RuntimeError("工作流未通过")
    return reply
