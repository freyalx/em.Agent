"""Process-local model selection. Only the public view may leave this module."""

import os
import re
import socket
import tomllib
from dataclasses import dataclass, field, replace
from ipaddress import ip_address
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx
from app.core.config import Settings
from app.modules.zpj_contracts import Schema, ValidationError
from pydantic import Field, SecretStr

Family = Literal["qwen", "deepseek", "gpt", "gemini", "claude", "custom"]


class Preset(Schema):
    family: Family
    name: str
    default_model: str
    models: list[str]
    api_url: str


def preset(family, name, url, *models):
    return Preset(
        family=family,
        name=name,
        api_url=url,
        models=list(models),
        default_model=models[0] if models else "",
    )


PRESETS = [
    preset(
        "qwen",
        "Qwen / 通义千问",
        "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        "qwen-plus",
        "qwen-max",
        "qwen3-235b-a22b",
    ),
    preset(
        "deepseek",
        "DeepSeek",
        "https://api.deepseek.com/chat/completions",
        "deepseek-chat",
        "deepseek-reasoner",
    ),
    preset(
        "gpt",
        "GPT / OpenAI",
        "https://api.openai.com/v1/chat/completions",
        "gpt-5.4",
        "gpt-4.1",
        "gpt-4o",
    ),
    preset(
        "gemini",
        "Gemini",
        "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        "gemini-2.5-pro",
        "gemini-2.5-flash",
    ),
    preset(
        "claude",
        "Claude / Claude Code",
        "https://api.anthropic.com/v1/messages",
        "claude-sonnet-4-20250514",
        "claude-opus-4-20250514",
    ),
    preset("custom", "自定义 API", ""),
]


class Selection(Schema):
    mode: Literal["default", "codex_cli", "http"]
    family: Family | None = None
    model: str = Field(default="", max_length=256)
    api_url: str = Field(default="", max_length=2048)
    api_key: SecretStr | None = Field(default=None, max_length=4096, repr=False)


class ActiveModelView(Schema):
    provider: Literal["http", "codex_cli", "offline"]
    family: Family | Literal["offline"]
    model: str
    display_name: str
    source: Literal["user_api", "codex_cli", "server_http", "offline"]
    api_url: str
    has_api_key: bool
    key_hint: str | None
    codex_available: bool
    codex_model: str
    presets: list[Preset] = PRESETS


@dataclass(frozen=True)
class RuntimeModelConfig:
    provider: str
    family: Family
    model: str
    url: str = ""
    key: str = field(default="", repr=False)

    def apply(self, base: Settings) -> Settings:
        return replace(
            base,
            llm_provider=self.provider,
            llm_family=self.family,
            llm_url=self.url,
            llm_model=self.model,
            llm_key=self.key,
            codex_model=self.model if self.provider == "codex_cli" else "",
        )


def resolve_settings(app_state, user_id) -> Settings:
    with app_state.model_lock:
        active = app_state.model_overrides.get(user_id)
    return active.apply(app_state.settings) if active else app_state.settings


def codex_name(settings, *, default="GPT · Codex 默认"):
    if settings.codex_model.strip():
        return settings.codex_model.strip()
    path = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex") / "config.toml"
    try:
        with path.open(encoding="utf-8") as config:
            for line in config:
                if line.lstrip().startswith("["):
                    break
                if re.match(r"^\s*model\s*=", line):
                    value = tomllib.loads(line)["model"]
                    if isinstance(value, str) and value.strip():
                        return value.strip()
                    break
    except (OSError, ValueError):
        pass
    return default


def endpoint(raw: str, family: Family) -> str:
    invalid = ValidationError(
        message="请填写 HTTPS 接口或本机回环 HTTP 地址，不含凭据、查询参数或片段"
    )
    raw = raw.strip()
    if re.search(r"[\s\\?#\x00-\x1f]", raw):
        raise invalid
    try:
        url = httpx.URL(raw)
        host = url.host.rstrip(".").lower()
        parsed = urlsplit(raw)
        if (
            not host
            or parsed.username is not None
            or "%" in parsed.netloc
            or parsed.hostname != url.host
            or parsed.port == 0
        ):
            raise invalid
        if url.scheme != "https" and not (
            url.scheme == "http" and url.host in {"localhost", "127.0.0.1"}
        ):
            raise invalid
        if host in {"metadata", "metadata.google.internal", "metadata.azure.internal"}:
            raise invalid
        try:
            addr = ip_address(socket.inet_aton(host))
        except OSError:
            addr = ip_address(host) if ":" in host else None
        if addr is not None:
            addr = getattr(addr, "ipv4_mapped", None) or addr
            if (
                addr.is_link_local
                or addr.is_unspecified
                or addr.is_multicast
                or str(addr) in {"100.100.100.200", "fd00:ec2::254", "168.63.129.16"}
            ):
                raise invalid
    except (ValueError, httpx.InvalidURL):
        raise invalid from None
    path = url.path.rstrip("/")
    result = str(url).rstrip("/")
    if not path:
        for preset in PRESETS:
            if preset.family == family and urlsplit(preset.api_url).hostname == host:
                return result + urlsplit(preset.api_url).path
    if not path or path.endswith("/v1"):
        if family == "claude":
            return result + ("/messages" if path else "/v1/messages")
        return result + "/chat/completions"
    return result


def configure(body: Selection, previous: RuntimeModelConfig | None):
    if body.mode == "default":
        return None
    model = body.model.strip()
    if model.startswith("-") or any(ord(ch) < 32 for ch in model):
        raise ValidationError(message="请检查模型 ID")
    if body.mode == "codex_cli":
        return RuntimeModelConfig("codex_cli", "gpt", model)
    if not body.family or not model:
        raise ValidationError(message="请选择模型家族并填写模型 ID")
    url = endpoint(body.api_url, body.family)
    key = body.api_key.get_secret_value().strip() if body.api_key else ""
    if not key and previous and (previous.family, previous.url) == (body.family, url):
        key = previous.key
    if not key:
        raise ValidationError(
            message="首次配置或更换模型家族、接口地址时，请填写 API Key"
        )
    if (
        not re.fullmatch(r"[!-~]+", key)
        or (len(key) >= 6 and (key in url or key in model))
        or key == model
    ):
        raise ValidationError(message="请检查 API Key，只能在密钥框中填写")
    return RuntimeModelConfig("http", body.family, model, url, key)


def describe(base: Settings, override: RuntimeModelConfig | None) -> ActiveModelView:
    cfg = override.apply(base) if override else base
    local = base.provider == "codex_cli"
    codex = codex_name(base) if local else ""
    url, key = "", ""
    if cfg.provider == "http":
        source = "user_api" if override else "server_http"
        key = cfg.llm_key
        parts = urlsplit(cfg.llm_url)
        url = parts._replace(
            netloc=parts.netloc.split("@")[-1], query="", fragment=""
        ).geturl()
        if key and len(key) >= 6 and key in url:
            url = ""
        model = cfg.llm_model
        family = cfg.llm_family or next(
            (
                p.family
                for p in PRESETS
                if url
                and (
                    urlsplit(p.api_url).hostname == parts.hostname
                    or model.lower().startswith(p.family)
                )
            ),
            "custom",
        )
    elif cfg.provider == "codex_cli":
        family, source, model = (
            "gpt",
            "codex_cli",
            cfg.codex_model.strip() or (codex if not override else codex_name(cfg)),
        )
    else:
        family, source, model = "offline", "offline", "离线模式"
    hint = "••••" + (key[-4:] if len(key) >= 9 else "") if key and override else None
    return ActiveModelView(
        provider=cfg.provider,
        family=family,
        source=source,
        model=model,
        display_name=model,
        api_url=url,
        has_api_key=bool(key),
        key_hint=hint,
        codex_available=local,
        codex_model=codex,
    )
