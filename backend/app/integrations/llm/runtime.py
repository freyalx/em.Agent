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
from app.core.config import ReasoningEffort, Settings, normalize_effort
from app.modules.zpj_contracts import Schema, ValidationError
from pydantic import Field, SecretStr

Family = Literal["qwen", "deepseek", "gpt", "gemini", "claude", "custom"]


class ModelOption(Schema):
    id: str
    label: str
    badge: str = ""
    note: str = ""


class EffortOption(Schema):
    value: ReasoningEffort
    label: str
    short: str
    hint: str


EFFORT_HINTS = {
    "auto": "沿用接口默认策略",
    "none": "直接输出，不展开思考过程",
    "low": "响应更快、消耗更低",
    "medium": "速度与推理深度均衡",
    "high": "适合复杂建模与方案推演",
    "xhigh": "长链路深度推理，耗时较长",
    "max": "最高单次推理深度",
    "ultra": "极致多步推演与深度规划",
}


class Preset(Schema):
    family: Family
    name: str
    default_model: str
    models: list[str]
    model_options: list[ModelOption]
    effort_options: list[EffortOption]
    default_effort: ReasoningEffort
    api_url: str


def preset(
    family: Family,
    name: str,
    url: str,
    *options: ModelOption,
    efforts: list[tuple[ReasoningEffort, str]],
    default_effort: ReasoningEffort,
):
    models = [option.id for option in options]
    return Preset(
        family=family,
        name=name,
        api_url=url,
        models=models,
        model_options=list(options),
        default_model=models[0] if models else "",
        effort_options=[
            EffortOption(value=value, label=label, short=label, hint=EFFORT_HINTS[value])
            for value, label in efforts
        ],
        default_effort=default_effort,
    )


PRESETS = [
    preset(
        "qwen",
        "Qwen / 通义千问",
        "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        ModelOption(
            id="qwen4-max",
            label="Qwen4 Max",
            badge="最新",
            note="旗舰 2.4T MoE · 1M 上下文 · 深度推理",
        ),
        ModelOption(
            id="qwen4-35b-a3b",
            label="Qwen4 35B-A3B",
            badge="最新",
            note="Qwen4 开源稀疏 MoE · 轻快高效",
        ),
        ModelOption(
            id="qwen3.8-max", label="Qwen3.8 Max", note="前代旗舰 · 多模态与复杂推演"
        ),
        ModelOption(
            id="qwen3.8-flash",
            label="Qwen3.8 Flash",
            note="稀疏注意力高速主力 · 低成本",
        ),
        ModelOption(
            id="qwen3.7-max", label="Qwen3.7 Max", note="长周期 Agent 推理旗舰"
        ),
        efforts=[
            ("none", "关闭"),
            ("low", "低"),
            ("medium", "中"),
            ("high", "高"),
            ("xhigh", "极高"),
        ],
        default_effort="high",
    ),
    preset(
        "deepseek",
        "DeepSeek",
        "https://api.deepseek.com/chat/completions",
        ModelOption(
            id="deepseek-v4-pro",
            label="DeepSeek-V4 Pro",
            badge="旗舰",
            note="原生 API 旗舰 · 复杂推理与代码",
        ),
        ModelOption(
            id="deepseek-flash",
            label="DeepSeek-V4.1 Flash",
            badge="最新",
            note="原生 API 主力（底层 V4.1-Flash-1214）",
        ),
        ModelOption(
            id="deepseek-v4-flash",
            label="DeepSeek-V4 Flash",
            note="原生 API 兼容路由（自动指向 V4.1 Flash）",
        ),
        ModelOption(
            id="deepseek-v3.2",
            label="DeepSeek-V3.2",
            note="思考模式原生工具调用（兼容网关/私有部署）",
        ),
        ModelOption(
            id="deepseek-v3.1",
            label="DeepSeek-V3.1",
            note="混合思考架构（兼容网关/私有部署）",
        ),
        efforts=[("none", "关闭"), ("low", "低"), ("high", "高"), ("max", "Max")],
        default_effort="high",
    ),
    preset(
        "gpt",
        "GPT / OpenAI",
        "https://api.openai.com/v1/chat/completions",
        ModelOption(id="gpt-6.3-astra", label="GPT-6.3 Astra", badge="最新"),
        ModelOption(id="gpt-6.2-astra", label="GPT-6.2 Astra"),
        ModelOption(id="gpt-6.2-sol", label="GPT-6.2 Sol"),
        ModelOption(id="gpt-6.1-terra", label="GPT-6.1 Terra"),
        ModelOption(id="gpt-6.1-sol", label="GPT-6.1 Sol"),
        ModelOption(id="gpt-6-astra", label="GPT-6 Astra"),
        ModelOption(id="gpt-6-sol", label="GPT-6 Sol"),
        ModelOption(id="gpt-6-luna", label="GPT-6 Luna"),
        ModelOption(id="gpt-5.6-luna", label="GPT-5.6 Luna"),
        efforts=[
            ("low", "轻度"),
            ("medium", "中"),
            ("high", "高"),
            ("xhigh", "极高"),
            ("max", "Max"),
            ("ultra", "Ultra"),
        ],
        default_effort="medium",
    ),
    preset(
        "gemini",
        "Gemini",
        "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        ModelOption(id="gemini-4-neon", label="Gemini Neon", badge="最新"),
        ModelOption(id="gemini-4-carbon", label="Gemini Carbon"),
        ModelOption(id="gemini-helium", label="Gemini Helium", badge="最新"),
        ModelOption(id="gemini-4-hydrogen", label="Gemini Hydrogen"),
        efforts=[
            ("low", "Low"),
            ("medium", "Medium"),
            ("high", "High"),
            ("xhigh", "Extra High"),
        ],
        default_effort="medium",
    ),
    preset(
        "claude",
        "Claude / Claude Code",
        "https://api.anthropic.com/v1/messages",
        ModelOption(id="claude-opus-5-6", label="Claude Opus 5.6"),
        ModelOption(id="claude-sonnet-5-6", label="Claude Sonnet 5.6"),
        efforts=[
            ("low", "Low"),
            ("medium", "Medium"),
            ("high", "High"),
            ("xhigh", "Extra High"),
            ("max", "Max"),
        ],
        default_effort="medium",
    ),
    preset(
        "custom",
        "自定义 API",
        "",
        efforts=[
            ("auto", "默认"),
            ("low", "低"),
            ("medium", "中"),
            ("high", "高"),
            ("xhigh", "极高"),
        ],
        default_effort="auto",
    ),
]


class Selection(Schema):
    mode: Literal["default", "codex_cli", "http"]
    family: Family | None = None
    reasoning_effort: ReasoningEffort = "auto"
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
    reasoning_effort: ReasoningEffort = "auto"
    has_override: bool = False
    presets: list[Preset] = PRESETS


@dataclass(frozen=True)
class RuntimeModelConfig:
    provider: str
    family: Family
    model: str
    url: str = ""
    key: str = field(default="", repr=False)
    reasoning_effort: ReasoningEffort = "auto"

    def apply(self, base: Settings) -> Settings:
        return replace(
            base,
            llm_provider=self.provider,
            llm_family=self.family,
            llm_url=self.url,
            llm_model=self.model,
            llm_key=self.key,
            llm_reasoning_effort=self.reasoning_effort,
            codex_model=(self.model or base.codex_model)
            if self.provider == "codex_cli"
            else "",
        )


def resolve_settings(app_state, user_id) -> Settings:
    with app_state.model_lock:
        active = app_state.model_overrides.get(user_id)
    return active.apply(app_state.settings) if active else app_state.settings


def _codex_setting(name: str) -> str:
    path = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex") / "config.toml"
    try:
        with path.open(encoding="utf-8") as config:
            for line in config:
                if line.lstrip().startswith("["):
                    break
                if re.match(rf"^\s*{name}\s*=", line):
                    value = tomllib.loads(line)[name]
                    return value.strip() if isinstance(value, str) else ""
    except (OSError, ValueError):
        pass
    return ""


def codex_name(settings, *, default="GPT · Codex 默认"):
    return settings.codex_model.strip() or _codex_setting("model") or default


def model_display_name(model: str, family: str = "") -> str:
    if family == "gpt" and model == "GPT · Codex 默认":
        model = next(p.default_model for p in PRESETS if p.family == "gpt")
    for preset in PRESETS:
        for option in preset.model_options:
            if option.id == model:
                return option.label
    return model


def codex_effort(settings) -> ReasoningEffort:
    effort = normalize_effort(settings.llm_reasoning_effort)
    if effort == "auto" and settings.provider == "codex_cli":
        return normalize_effort(_codex_setting("model_reasoning_effort"))
    return effort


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


def _validate_effort(family: Family, effort: ReasoningEffort) -> None:
    # Older clients omit the effort, even for families without an auto tick.
    if effort == "auto":
        return
    preset = next(p for p in PRESETS if p.family == family)
    if not any(option.value == effort for option in preset.effort_options):
        raise ValidationError(message="当前厂商不支持该推理强度")


def configure(body: Selection, previous: RuntimeModelConfig | None):
    if body.mode == "default":
        return None
    model = body.model.strip()
    if model.startswith("-") or any(ord(ch) < 32 for ch in model):
        raise ValidationError(message="请检查模型 ID")
    if body.mode == "codex_cli":
        _validate_effort("gpt", body.reasoning_effort)
        return RuntimeModelConfig(
            "codex_cli", "gpt", model, reasoning_effort=body.reasoning_effort
        )
    if not body.family or not model:
        raise ValidationError(message="请选择模型家族并填写模型 ID")
    _validate_effort(body.family, body.reasoning_effort)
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
    return RuntimeModelConfig(
        "http", body.family, model, url, key, body.reasoning_effort
    )


def infer_http_family(model: str, url: str) -> Family:
    """Server defaults have no explicit family. Use the same fallback for UI and requests."""
    if not url:
        return "custom"
    host = urlsplit(url).hostname
    for preset in PRESETS:
        if urlsplit(preset.api_url).hostname == host or model.lower().startswith(
            preset.family
        ):
            return preset.family
    return "custom"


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
        family = cfg.llm_family or infer_http_family(model, url)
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
        display_name=model_display_name(model, family),
        api_url=url,
        has_api_key=bool(key),
        key_hint=hint,
        codex_available=local,
        codex_model=codex,
        has_override=override is not None,
        reasoning_effort=codex_effort(cfg) if cfg.provider != "offline" else "auto",
    )
