import os
from dataclasses import dataclass, field
from importlib.util import find_spec
from pathlib import Path
from typing import Literal, get_args

ReasoningEffort = Literal[
    "auto", "none", "low", "medium", "high", "xhigh", "max", "ultra"
]


def normalize_effort(value: str) -> ReasoningEffort:
    value = value.strip().lower()
    return value if value in get_args(ReasoningEffort) else "auto"


def default_effort() -> ReasoningEffort:
    return normalize_effort(os.getenv("EM_LLM_REASONING_EFFORT", "auto"))


@dataclass(frozen=True)
class Settings:
    database_url: str = field(
        default_factory=lambda: os.getenv(
            "DATABASE_URL", "sqlite:///.local/workspace.db"
        ),
        repr=False,
    )
    storage: Path = field(
        default_factory=lambda: Path(os.getenv("EM_STORAGE", ".local/files")).resolve()
    )
    secure_cookie: bool = field(
        default_factory=lambda: os.getenv("EM_SECURE_COOKIE") == "1"
    )
    llm_url: str = field(default_factory=lambda: os.getenv("EM_LLM_URL", ""))
    llm_key: str = field(
        default_factory=lambda: os.getenv("EM_LLM_KEY", ""), repr=False
    )
    llm_model: str = field(default_factory=lambda: os.getenv("EM_LLM_MODEL", ""))
    llm_provider: str = field(
        default_factory=lambda: os.getenv("EM_LLM_PROVIDER", "auto").strip().lower()
    )
    codex_bin: str = field(default_factory=lambda: os.getenv("EM_CODEX_BIN", "codex"))
    codex_model: str = field(default_factory=lambda: os.getenv("EM_CODEX_MODEL", ""))
    engine: str = field(default_factory=lambda: os.getenv("EM_ENGINE", "mock"))

    society_python: str = field(
        default_factory=lambda: os.getenv("EM_SOCIETY_PYTHON", "")
    )
    orchestrator: str = field(
        default_factory=lambda: os.getenv(
            "EM_ORCHESTRATOR", "openjiuwen" if find_spec("openjiuwen") else "direct"
        )
    )

    recover_local_runs: bool = field(
        default_factory=lambda: os.getenv("EM_RECOVER_LOCAL_RUNS") == "1"
    )

    llm_family: str = ""
    llm_reasoning_effort: ReasoningEffort = field(default_factory=default_effort)

    @property
    def provider(self) -> str:
        if self.llm_provider == "auto":
            return "http" if self.llm_url and self.llm_model else "offline"
        if self.llm_provider not in {"offline", "http", "codex_cli"}:
            raise ValueError("EM_LLM_PROVIDER 仅支持 auto、offline、http、codex_cli")
        if self.llm_provider == "http" and not (self.llm_url and self.llm_model):
            raise ValueError("HTTP 模式需要 EM_LLM_URL 和 EM_LLM_MODEL")
        return self.llm_provider
