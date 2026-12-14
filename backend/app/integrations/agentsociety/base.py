from pathlib import Path
from typing import Protocol

from app.modules.zpj_contracts import ValidationError

from .schemas import (
    BusinessEvent,
    EngineStatusReport,
    EngineSubmission,
    SimulationRunRequest,
)


class SimulationAdapter(Protocol):
    name: str

    def submit(self, request: SimulationRunRequest, run_dir: Path) -> EngineSubmission: ...

    def get_status(self, submission: EngineSubmission) -> EngineStatusReport: ...

    def read_events(self, submission: EngineSubmission) -> list[BusinessEvent]: ...


def resolve_run_dir(artifact_root: Path, project_id: str, experiment_id: str, run_id: str) -> Path:
    root = artifact_root.resolve()
    path = root
    for part in (project_id, experiment_id, run_id):
        if not part.strip() or part == "." or any(c in part for c in ("/", "\\", "..", "\0")):
            raise ValidationError(message="运行目录编号包含非法字符")
        path /= part
        # Also reject aliases to another project's directory inside the root.
        if path.is_symlink():
            raise ValidationError(message="运行目录不得使用符号链接")
    resolved = path.resolve()
    if not resolved.is_relative_to(root):
        raise ValidationError(message="运行目录超出允许范围")
    return resolved


def artifact(run_dir: Path, name: str) -> Path:
    """Use only fixed adapter-owned filenames under the validated run directory."""
    path = run_dir / name
    if path.is_symlink():
        raise ValidationError(message="运行文件不得使用符号链接")
    return path
