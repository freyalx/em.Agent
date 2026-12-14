"""Optional local AgentSociety integration based on the phase 0 source probe.

The host supplies the trusted env_modules/agents binding for its installed SDK.
No engine class names or executable code are taken from the user snapshot.
"""

import json
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping
from contextlib import closing
from importlib.util import find_spec
from pathlib import Path

from app.modules.zpj_contracts import ValidationError
from pydantic import ValidationError as SchemaError

from .base import artifact
from .compiler import compile_simulation_config
from .schemas import (
    BusinessEvent,
    CompiledSimulationConfig,
    EngineStatusReport,
    EngineSubmission,
    SimulationRunRequest,
)


def map_pid_json_to_status(pid_payload: Mapping, run_dir: Path) -> EngineStatusReport:
    status = pid_payload.get("status", "queued")
    failures = pid_payload.get("step_failures") or []
    if not isinstance(failures, list):
        failures = [failures]
    if status == "completed_with_errors":
        status = "completed"
        if not failures:
            failures = ["completed_with_errors"]
    # The probed CLI writes an ISO simulation clock. It is not elapsed minutes.
    elapsed = pid_payload.get("simulation_time")
    if isinstance(elapsed, str):
        try:
            elapsed = float(elapsed)
        except ValueError:
            elapsed = None
    return EngineStatusReport(
        engine_run_id=str(
            pid_payload.get("engine_run_id")
            or pid_payload.get("experiment_id")
            or pid_payload.get("pid")
            or run_dir.name
        ),
        run_dir=str(run_dir),
        status=status,
        replay_path=str(run_dir / "replay") if status == "completed" else None,
        step_count=pid_payload.get("step_count", 0),
        simulation_time=elapsed,
        started_at=pid_payload.get("start_time"),
        finished_at=pid_payload.get("end_time"),
        failure_reason=str(pid_payload.get("error") or "引擎运行失败")
        if status == "failed"
        else None,
        step_failures=[str(item) for item in failures],
    )


def extract_business_events_from_rows(rows: Iterable[Mapping]) -> list[BusinessEvent]:
    events = []
    for row in rows:
        data = row.get("business_event", row)
        if not isinstance(data, Mapping) or "event_type" not in data:
            continue
        try:
            # Replay datasets can also include unrelated SDK bookkeeping columns.
            events.append(
                BusinessEvent.model_validate(
                    {k: data[k] for k in BusinessEvent.model_fields if k in data}
                )
            )
        except SchemaError:
            continue
    return sorted(events, key=lambda event: event.seq)


class AgentSocietySDKAdapter:
    name = "agentsociety"

    def __init__(
        self,
        init_builder: Callable[[CompiledSimulationConfig], dict] | None = None,
        timeout_seconds: float = 3600,
    ):
        self.init_builder = init_builder
        self.timeout_seconds = timeout_seconds

    @staticmethod
    def engine_run_id_for(run_id: str) -> str:
        return run_id

    def submit(self, request: SimulationRunRequest, run_dir: Path) -> EngineSubmission:
        config = compile_simulation_config(request)
        run_dir.mkdir(parents=True, exist_ok=True)
        pid_path = artifact(run_dir, "pid.json")
        artifact(run_dir, "replay")
        if pid_path.exists():
            raise ValidationError("sdk_run_exists", "运行目录已有 pid.json，请使用新的运行编号")
        init_path = artifact(run_dir, "init_config.json")
        steps_path = artifact(run_dir, "steps.yaml")
        init = config.model_dump(mode="json")
        if self.init_builder is not None:
            init.update(self.init_builder(config))
        init_path.write_text(json.dumps(init, ensure_ascii=False, indent=2), encoding="utf-8")
        # JSON is a YAML 1.2 subset. One simulated minute per step.
        steps = {
            "start_t": "2000-01-01T00:00:00+00:00",
            "steps": [{"type": "run", "num_steps": config.horizon_minutes, "tick": 60}],
        }
        steps_path.write_text(json.dumps(steps, indent=2), encoding="utf-8")

        if find_spec("agentsociety2") is None:
            if find_spec("agentsociety") is not None:
                raise ValidationError(
                    "sdk_incompatible", "仅发现 agentsociety，尚未确认其 CLI 兼容性"
                )
            raise ValidationError(
                "sdk_unavailable", "未安装 agentsociety2 或 agentsociety，请使用 Mock 适配器"
            )
        if not init.get("agents") or not init.get("env_modules"):
            raise ValidationError(
                "sdk_binding_missing", "请先配置 SDK 的 agents 和 env_modules 业务映射"
            )
        # Executed on the worker thread. No detached process survives a normal return.
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "agentsociety2.society.cli",
                "--config",
                str(init_path),
                "--steps",
                str(steps_path),
                "--run-dir",
                str(run_dir),
                "--experiment-id",
                config.run_id,
            ],
            timeout=self.timeout_seconds,
            check=False,
        )
        if not pid_path.is_file():
            raise ValidationError(
                "sdk_no_status", f"SDK 未写入 pid.json，退出码 {result.returncode}"
            )
        if (
            result.returncode
            and json.loads(pid_path.read_text(encoding="utf-8")).get("status") != "failed"
        ):
            raise ValidationError("sdk_exit_error", f"SDK 异常退出，退出码 {result.returncode}")
        return EngineSubmission(
            engine_run_id=self.engine_run_id_for(request.run_id),
            run_id=config.run_id,
            run_dir=str(run_dir),
            adapter_name=self.name,
        )

    def get_status(self, submission: EngineSubmission) -> EngineStatusReport:
        directory = Path(submission.run_dir)
        payload = json.loads(artifact(directory, "pid.json").read_text(encoding="utf-8"))
        payload["engine_run_id"] = submission.engine_run_id
        report = map_pid_json_to_status(payload, directory)
        if not artifact(directory, "replay").is_dir():
            report.replay_path = None
        return report

    def read_events(self, submission: EngineSubmission) -> list[BusinessEvent]:
        directory = artifact(Path(submission.run_dir), "replay")
        if not directory.is_dir():
            return []
        from agentsociety2.storage.replay_reader import ReplayReader

        with closing(ReplayReader(directory)) as reader:
            rows = (
                row
                for dataset in reader.load_dataset_catalog()
                if any(
                    col["column_name"] in ("event_type", "business_event")
                    for col in dataset["columns"]
                )
                for row in reader.fetch_dataset_rows(dataset)["rows"]
            )
            return extract_business_events_from_rows(rows)
