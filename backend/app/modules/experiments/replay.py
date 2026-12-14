"""Read only the canonical event file of a completed run, never a client path."""

import os
from collections.abc import Iterator
from pathlib import Path
from stat import S_ISREG

from app.integrations.agentsociety.base import resolve_run_dir
from app.integrations.agentsociety.schemas import BusinessEvent

from ..zpj_contracts import ValidationError
from .models import Run


class ReplayUnavailable(Exception):
    """Safe to display as a comparison note without leaking a filesystem path."""


def iter_run_events(project_id: str, run: Run) -> Iterator[BusinessEvent]:
    if run.status != "completed":
        raise ReplayUnavailable(run.failure_reason or "运行尚未完成")
    if not run.replay_path or not run.run_dir:
        raise ReplayUnavailable("没有可读取的业务回放")
    try:
        directory = Path(run.run_dir)
        replay = Path(run.replay_path)
        if not directory.is_absolute() or directory.resolve() != directory:
            raise ReplayUnavailable("运行目录不安全")
        expected = resolve_run_dir(
            directory.parent.parent.parent, project_id, run.experiment_id, run.id
        )
        if directory != expected or replay != expected / "events.jsonl" or replay.is_symlink():
            raise ReplayUnavailable("回放路径不符合安全要求或格式不支持")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(replay, flags), "rb") as stream:
            if not S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ReplayUnavailable("回放路径不是普通文件")
            for line in stream:
                yield BusinessEvent.model_validate_json(line)
    except FileNotFoundError as exc:
        raise ReplayUnavailable("回放文件不存在") from exc
    except (OSError, RuntimeError, ValueError, ValidationError) as exc:
        raise ReplayUnavailable("回放文件不可读或事件格式异常") from exc
