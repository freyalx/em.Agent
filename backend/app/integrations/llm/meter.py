"""A task-local model ledger. Missing provider usage, including CLI usage, stays unknown."""

import os
from contextlib import contextmanager
from contextvars import ContextVar

from app.algorithms.controls import Budget, Paused

_USAGE = ContextVar("usage", default=None)


def task_budget(*, team=False):
    return Budget(
        max_requests=int(os.getenv("EM_TASK_MODEL_REQUESTS", "5" if team else "1")),
        seconds=float(os.getenv("EM_TASK_SECONDS", "120")),
        max_cost=float(os.environ["EM_TASK_COST"])
        if "EM_TASK_COST" in os.environ
        else None,
        max_tokens=int(os.environ["EM_TASK_TOKENS"])
        if "EM_TASK_TOKENS" in os.environ
        else None,
    )


def record_usage(event):
    target = _USAGE.get()
    if target is None or not isinstance(event, dict):
        return
    usage = event.get("usage") or (event.get("message") or {}).get("usage")
    if isinstance(usage, dict):
        for key in (
            "total_tokens",
            "input_tokens",
            "output_tokens",
            "prompt_tokens",
            "completion_tokens",
        ):
            if type(usage.get(key)) is int and usage[key] >= 0:
                target[key] = usage[key]


@contextmanager
def measured(budget, settings, role, request_id):
    from .client import ModelUnavailable

    if settings.provider == "offline":
        yield
        return
    provider = settings.provider
    model = settings.codex_model if provider == "codex_cli" else settings.llm_model
    try:
        budget.start(role, model or provider, request_id)
    except Paused as error:
        raise ModelUnavailable(str(error)) from error
    usage = {}
    key = _USAGE.set(usage)
    failed = True
    try:
        yield
        failed = False
    finally:
        _USAGE.reset(key)
        tokens = usage.get("total_tokens")
        for one, two in (
            ("input_tokens", "output_tokens"),
            ("prompt_tokens", "completion_tokens"),
        ):
            if tokens is None and one in usage and two in usage:
                tokens = usage[one] + usage[two]
        budget.finish(tokens=tokens, failed=failed)
