"""Trusted local AgentSociety runner, isolated from backend/CLI credentials."""

import hashlib
import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

from app.modules.zpj_contracts import ValidationError

from .base import artifact, resolve_run_dir
from .compiler import compile_simulation_config, local_inputs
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

    @staticmethod
    def fingerprint(inputs):
        program = DRIVER.read_bytes()
        material = {
            k: v for k, v in inputs.items() if k not in ("run_id", "experiment_id")
        }
        return hashlib.sha256(
            program + json.dumps(material, sort_keys=True, allow_nan=False).encode()
        ).hexdigest()

    def _restore_reference(self, request, directory, key, env):
        if not request.is_baseline or not request.reuse_baseline:
            return False
        parent, source = request.reuse_baseline
        root = directory.parents[2]
        if directory != resolve_run_dir(
            root, request.project_id, request.experiment_id, request.run_id
        ):
            raise ValidationError(message="参照运行目录与项目不符")
        origin = resolve_run_dir(root, request.project_id, parent, source)
        receipt_file = artifact(origin, "execution.json")
        events = artifact(origin, "events.jsonl")
        if not receipt_file.is_file() or not events.is_file():
            return False
        receipt = self.receipt(origin)
        if (
            receipt.get("engine") != "agentsociety2"
            or receipt.get("run_id") != source
            or receipt.get("fingerprint") != key
            or receipt.get("reused_from_run_id")
        ):
            return False
        version = subprocess.run(
            [
                self.python,
                "-I",
                "-c",
                "from importlib.metadata import version; print(version('agentsociety2'))",
            ],
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if version.returncode or version.stdout.strip() != receipt.get("version"):
            return False
        content = events.read_bytes()
        if hashlib.sha256(content).hexdigest() != receipt.get("events_sha256"):
            raise ValidationError(message="原参照回放已改变，不能复用")
        artifact(directory, "events.pending").write_bytes(content)
        # Keep the actual SDK receipt untouched. A separate local execution
        # record identifies this as a reference replay, never an extra sample.
        artifact(directory, "source-receipt.json").write_bytes(
            receipt_file.read_bytes()
        )
        receipt.update(
            run_id=request.run_id, reused_from_run_id=source, elapsed_seconds=0
        )
        artifact(directory, "execution.json").write_text(
            json.dumps(receipt), encoding="utf8"
        )
        return True

    def submit(self, request: SimulationRunRequest, run_dir: Path):
        config = compile_simulation_config(request)
        safe = local_inputs(config)
        run_dir = run_dir.resolve()
        run_dir.mkdir(parents=True, exist_ok=True)
        if any(run_dir.iterdir()):
            raise ValidationError(
                "sdk_run_exists", "工作目录已经有数据，请重新创建运行"
            )
        path = artifact(run_dir, "config.json")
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
        key = self.fingerprint(safe)
        if not self._restore_reference(request, run_dir, key, env):
            self._launch(run_dir, env)
        receipt = self.receipt(run_dir)
        if (
            receipt["engine"] != "agentsociety2"
            or receipt["run_id"] != request.run_id
            or receipt["steps"] < 1
        ):
            raise ValidationError("sdk_invalid", "执行回执与当前运行不符")
        self.publish(run_dir, config.workloads, receipt["events"])
        if "reused_from_run_id" not in receipt:
            with artifact(run_dir, "events.jsonl").open("rb") as stream:
                receipt.update(
                    fingerprint=key,
                    events_sha256=hashlib.file_digest(stream, "sha256").hexdigest(),
                )
            artifact(run_dir, "execution.json").write_text(
                json.dumps(receipt), encoding="utf8"
            )
        return EngineSubmission(
            engine_run_id=request.run_id,
            run_id=request.run_id,
            run_dir=str(run_dir),
            adapter_name=self.name,
        )

    def _launch(self, run_dir, env):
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
