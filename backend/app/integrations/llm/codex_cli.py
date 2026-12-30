"""Optional local development adapter. Use a trusted, single-user machine."""

import json
import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore
from urllib.parse import urlsplit

from app.modules.zpj_contracts import ContractError
from fastapi import Request

from .runtime import codex_effort, codex_name

_slots = BoundedSemaphore(2)
_LOCAL = {"127.0.0.1", "::1", "localhost"}


class CodexError(Exception):
    pass


def _failure_message(stderr: bytes | None) -> str:
    # Only return fixed messages. CLI output can contain prompts and credentials.
    error = (stderr or b"").lower()
    if b"usage limit" in error or b"usage_limit_reached" in error:
        return "Codex 用量已达上限，请检查账号额度"
    if b"401 unauthorized" in error or b"not logged in" in error:
        return "Codex 登录失效，请检查当前账号的登录状态"
    if b"workspace routing discovery failed" in error:
        return "Codex 工作区路由发现失败，请检查网络和代理设置"
    if b"error sending request" in error or b"connection failed" in error:
        return "Codex 连接失败，请检查网络和代理设置"
    return "Codex CLI 调用失败，请稍后重试"


class LocalOnly(ContractError):
    status_code = 403


def require_local_request(request: Request):
    """Do not expose the developer's CLI login to remote clients."""
    try:
        origin = request.headers.get("origin")
        local = (
            request.client is not None
            and request.client.host in _LOCAL
            and request.url.hostname in _LOCAL
            and (origin is None or urlsplit(origin).hostname in _LOCAL)
            and "forwarded" not in request.headers
            and "x-forwarded-for" not in request.headers
        )
    except ValueError:
        local = False
    if not local:
        raise LocalOnly("local_only", "Codex CLI 模式仅供本机直接联调")


def _command(settings):
    executable = shutil.which(settings.codex_bin)
    if not executable or (
        os.name == "nt" and Path(executable).suffix.lower() != ".exe"
    ):
        raise CodexError("请将 EM_CODEX_BIN 设为 Codex 可执行文件的路径")
    args = [
        str(Path(executable).resolve()),
        "exec",
        "--skip-git-repo-check",
        "--sandbox",
        "read-only",
        "--ephemeral",
        "--ignore-user-config",
        "-c",
        'web_search="disabled"',
    ]
    for feature in (
        "shell_tool",
        "apps",
        "hooks",
        "view_image",
        "plugins",
        "multi_agent",
    ):
        args.extend(["--disable", feature])
    # --ignore-user-config must not silently discard the model shown in the picker.
    model = codex_name(settings, default="")
    if model:
        args.extend(["--model", model])
    effort = codex_effort(settings)
    if effort != "auto":
        args.extend(["-c", f'model_reasoning_effort="{effort}"'])
    return [*args, "-"]


def run_codex(settings, system, context):
    prompt = (
        "仅执行文字分析。不要使用工具、执行命令、读写文件或访问外部资源。"
        "直接给出要求的最终结果，不输出过程或 Markdown 代码围栏。\n"
        + system
        + "\n以下为本次输入数据\n"
        + json.dumps(context, ensure_ascii=False)
    ).encode("utf-8")
    # Do not pass the application's database URL, HTTP model key or project directory.
    allowed = {
        "PATH",
        "SystemRoot",
        "SYSTEMROOT",
        "USERPROFILE",
        "HOME",
        "APPDATA",
        "LOCALAPPDATA",
        "TMP",
        "TEMP",
        "LANG",
        "LC_ALL",
        "CODEX_HOME",
        "CODEX_API_KEY",
    }
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"):
        allowed.update((key, key.lower()))
    env = {key: os.environ[key] for key in allowed if key in os.environ}
    if not _slots.acquire(timeout=5):
        raise CodexError("本机 Codex 正忙")
    try:
        with TemporaryDirectory(prefix="emagent-llm-") as cwd:
            result = subprocess.run(
                _command(settings),
                input=prompt,
                cwd=cwd,
                env=env,
                shell=False,
                capture_output=True,
                timeout=180,
                check=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        answer = result.stdout.decode("utf-8").strip()
        if not answer:
            raise CodexError("未获取到回答")
        return answer
    except subprocess.TimeoutExpired:
        raise CodexError("Codex 请求超时，请稍后重试") from None
    except subprocess.CalledProcessError as exc:
        raise CodexError(_failure_message(exc.stderr)) from None
    except (OSError, UnicodeError, subprocess.SubprocessError) as exc:
        raise CodexError("Codex CLI 调用失败") from exc
    finally:
        _slots.release()
