"""Trusted local AgentSociety runner, isolated from backend/CLI credentials."""

import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

from app.modules.zpj_contracts import ValidationError

from .base import artifact
from .compiler import compile_simulation_config
from .schemas import (
    BusinessEvent,
    EngineStatusReport,
    EngineSubmission,
    SimulationRunRequest,
)

DRIVER = Path(__file__).with_name("business_runner.py").resolve()


class LocalSocietyAdapter:
    name = "agentsociety"

    def __init__(self, python: str = "", timeout_seconds: float = 300):
        self.python = str(Path(python or sys.executable).absolute())
        self.timeout = timeout_seconds

    @staticmethod
    def engine_run_id_for(run_id):
        return run_id

    def submit(self, request: SimulationRunRequest, run_dir: Path):
        config = compile_simulation_config(request)
        missing = {w.task_type for w in config.workloads} - {
            a["task_type"] for a in config.allocations
        }
        if missing:
            raise ValidationError(
                "missing_allocation",
                "以下任务未设置分工，请补充后再运行：" + "、".join(sorted(missing)),
            )
        run_dir = run_dir.resolve()
        run_dir.mkdir(parents=True, exist_ok=True)
        if any(run_dir.iterdir()):
            raise ValidationError(
                "sdk_run_exists", "工作目录已经有数据，请重新创建运行"
            )
        path = artifact(run_dir, "config.json")
        # Only execution parameters cross the process boundary.
        safe = config.model_dump(mode="json")
        safe["extra_conditions"] = {
            k: v
            for k, v in safe["extra_conditions"].items()
            if k == "task_timeout_minutes"
        }
        path.write_text(json.dumps(safe, ensure_ascii=False), encoding="utf8")
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in {
                "SYSTEMROOT",
                "PATH",
                "TMP",
                "TEMP",
                "HOME",
                "USERPROFILE",
                "APPDATA",
                "LOCALAPPDATA",
                "LANG",
                "WINDIR",
            }
        }
        env.update(
            HF_HUB_OFFLINE="1",
            MEM0_TELEMETRY="False",
            ANONYMIZED_TELEMETRY="False",
            LITELLM_LOCAL_MODEL_COST_MAP="True",
        )
        try:
            with artifact(run_dir, "sdk.log").open("xb") as log:
                result = subprocess.run(
                    [self.python, "-I", "-X", "utf8", str(DRIVER), str(run_dir)],
                    cwd=run_dir,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    timeout=self.timeout,
                    check=False,
                )
        except subprocess.TimeoutExpired as exc:
            raise ValidationError(
                "sdk_timeout", "AgentSociety 执行超时，请检查任务量"
            ) from exc
        except OSError as exc:
            raise ValidationError(
                "sdk_unavailable", "无法启动 AgentSociety，请核对 EM_SOCIETY_PYTHON"
            ) from exc
        if result.returncode:
            raise ValidationError(
                "sdk_failed",
                "AgentSociety 执行失败，请检查本地版 SDK 及运行日志 sdk.log",
            )
        receipt = self.receipt(run_dir)
        if (
            receipt["engine"] != "agentsociety2"
            or receipt["run_id"] != request.run_id
            or receipt["steps"] < 1
        ):
            raise ValidationError("sdk_invalid", "执行回执与当前运行不符")
        self.publish(run_dir, config.workloads, receipt["events"])
        return EngineSubmission(
            engine_run_id=request.run_id,
            run_id=request.run_id,
            run_dir=str(run_dir),
            adapter_name=self.name,
        )

    @staticmethod
    def receipt(directory):
        return json.loads(
            artifact(directory, "execution.json").read_text(encoding="utf8")
        )

    @staticmethod
    def publish(directory, workloads, expected):
        """Never publish incomplete, duplicate or non-chronological task histories."""
        pending = artifact(directory, "events.pending")
        tasks = {}
        counts = Counter()
        clock = 0
        seq = 0
        with pending.open(encoding="utf8") as src:
            for line in src:
                event = BusinessEvent.model_validate_json(line)
                seq += 1
                if (
                    event.seq != seq
                    or event.event_id != f"event-{seq}"
                    or event.timestamp_minutes < clock
                ):
                    raise ValidationError("sdk_invalid", "回放事件顺序异常")
                clock = event.timestamp_minutes
                if event.event_type == "task_created":
                    if event.task_id in tasks:
                        raise ValidationError("sdk_invalid", "回放包含重复任务")
                    tasks[event.task_id] = event.task_type
                    counts[event.task_type] += 1
                if tasks.get(event.task_id) != event.task_type:
                    raise ValidationError("sdk_invalid", "回放任务关联错误")
                if event.event_type in ("task_completed", "task_failed"):
                    tasks[event.task_id] = None
        requested = Counter()
        for item in workloads:
            requested[item.task_type] += item.count
        if not seq or seq != expected or any(tasks.values()) or counts != requested:
            raise ValidationError("sdk_invalid", "回放不完整，未发布指标")
        pending.replace(artifact(directory, "events.jsonl"))

    def get_status(self, submission):
        directory = Path(submission.run_dir)
        info = self.receipt(directory)
        return EngineStatusReport(
            engine_run_id=submission.engine_run_id,
            status="completed",
            run_dir=submission.run_dir,
            replay_path=str(artifact(directory, "events.jsonl")),
            step_count=info["steps"],
            simulation_time=info["elapsed_seconds"],
        )

    def read_events(self, submission):
        with artifact(Path(submission.run_dir), "events.jsonl").open(
            encoding="utf8"
        ) as replay:
            return [BusinessEvent.model_validate_json(line) for line in replay]
