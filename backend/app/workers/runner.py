"""One worker job per experiment. Persistence belongs to the injected store."""

from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic, sleep
from typing import Protocol

from app.integrations.agentsociety.base import SimulationAdapter, resolve_run_dir
from app.integrations.agentsociety.metrics import compute_run_metrics
from app.integrations.agentsociety.schemas import (
    BusinessEvent,
    EngineRunStatus,
    EngineStatusReport,
    EngineSubmission,
    ExperimentAggregateStatus,
    MetricRecord,
    SimulationRunRequest,
)
from app.modules.zpj_contracts import Schema, ValidationError


class RunStoreProtocol(Protocol):
    def mark_run_running(
        self, run_id: str, engine_run_id: str, run_dir: str, started_at: datetime
    ) -> None: ...

    def mark_run_completed(
        self,
        run_id: str,
        replay_path: str | None,
        step_failures: list[str],
        finished_at: datetime,
    ) -> None: ...

    def mark_run_failed(self, run_id: str, failure_reason: str, finished_at: datetime) -> None: ...

    def save_run_metrics(self, run_id: str, metrics: list[MetricRecord]) -> None: ...

    def update_experiment_status(
        self,
        experiment_id: str,
        status: ExperimentAggregateStatus,
        finished_at: datetime | None,
    ) -> None: ...


class ExperimentExecutionSummary(Schema):
    experiment_id: str
    status: ExperimentAggregateStatus
    run_statuses: dict[str, EngineRunStatus]
    failure_reasons: dict[str, str]
    finished_at: datetime | None


def aggregate_experiment_status(run_statuses: list[EngineRunStatus]) -> ExperimentAggregateStatus:
    states = set(run_statuses)
    if not states or states == {"queued"}:
        return "queued"
    if "running" in states or "queued" in states:
        return "running"
    if states == {"completed"}:
        return "completed"
    if states == {"failed"}:
        return "failed"
    return "partial_failed"


class SimulationWorker:
    def __init__(
        self,
        adapter: SimulationAdapter,
        store: RunStoreProtocol,
        artifact_root: Path,
        max_workers: int = 2,
        *,
        poll_interval: float = 0.1,
        timeout_seconds: float = 3600,
    ):
        self.adapter = adapter
        self.store = store
        self.artifact_root = Path(artifact_root)
        self.pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="simulation")
        self.poll_interval = poll_interval
        self.timeout_seconds = timeout_seconds

    def _wait(self, submission: EngineSubmission) -> EngineStatusReport:
        deadline = monotonic() + self.timeout_seconds
        while True:
            report = self.adapter.get_status(submission)
            if report.status in ("completed", "failed"):
                return report
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError("等待引擎运行结束超时")
            sleep(min(self.poll_interval, remaining))

    def execute_experiment_sync(
        self,
        experiment_id: str,
        requests: list[SimulationRunRequest],
    ) -> ExperimentExecutionSummary:
        if not requests or len({r.run_id for r in requests}) != len(requests):
            raise ValidationError(message="实验需要非空且不重复的运行编号")
        if sum(r.is_baseline for r in requests) > 1:
            raise ValidationError(message="同一实验只能有一个基线")
        if any(
            r.experiment_id != experiment_id or r.project_id != requests[0].project_id
            for r in requests
        ):
            raise ValidationError(message="运行必须属于指定实验和同一项目")

        if any(
            r.model.id != requests[0].model.id or r.snapshot != requests[0].snapshot
            for r in requests
        ):
            raise ValidationError(message="同一实验必须使用相同的模型版本与输入快照")

        statuses: dict[str, EngineRunStatus] = {}
        failures = {}
        successes: dict[str, tuple[EngineStatusReport, list[BusinessEvent]]] = {}
        baseline_id = next((r.run_id for r in requests if r.is_baseline), None)
        self.store.update_experiment_status(experiment_id, "running", None)

        def fail(run_id: str, reason: str):
            failures[run_id] = reason
            statuses[run_id] = "failed"
            try:
                self.store.mark_run_failed(run_id, reason, datetime.now(UTC))
            except Exception as exc:  # noqa: BLE001 - Keep other runs alive.
                failures[run_id] = f"{reason}（失败状态未保存：{type(exc).__name__}）"

        for request in sorted(requests, key=lambda item: not item.is_baseline):
            run_id = request.run_id
            try:
                directory = resolve_run_dir(
                    self.artifact_root, request.project_id, experiment_id, run_id
                )
                started = datetime.now(UTC)
                # Blocking local adapters know their ID before execution.
                # Remote adapters may only receive an ID after submitting.
                identify = getattr(self.adapter, "engine_run_id_for", None)
                if identify is not None:
                    self.store.mark_run_running(run_id, identify(run_id), str(directory), started)
                submission = self.adapter.submit(request, directory)
                if identify is None:
                    self.store.mark_run_running(
                        run_id, submission.engine_run_id, submission.run_dir, started
                    )
                report = self._wait(submission)
                if report.status == "failed":
                    raise RuntimeError(report.failure_reason or "仿真引擎运行失败")
                successes[run_id] = report, self.adapter.read_events(submission)
            except Exception as exc:  # noqa: BLE001 - Isolate errors from any injected engine.
                fail(run_id, str(exc) or type(exc).__name__)

        # Publish completion only after metrics have been persisted. A failed
        # baseline must never supply a denominator for later runs.
        baseline_events = None
        for run_id, (report, events) in successes.items():
            try:
                metrics = compute_run_metrics(
                    events,
                    unit_costs=requests[0].snapshot.unit_costs,
                    baseline_events=baseline_events,
                    is_baseline=run_id == baseline_id,
                )
                self.store.save_run_metrics(run_id, metrics)
                self.store.mark_run_completed(
                    run_id,
                    report.replay_path,
                    report.step_failures,
                    report.finished_at or datetime.now(UTC),
                )
                statuses[run_id] = "completed"
                if run_id == baseline_id:
                    baseline_events = events
            except Exception as exc:  # noqa: BLE001 - Isolate persistence errors per run.
                fail(run_id, str(exc) or type(exc).__name__)

        status = aggregate_experiment_status(list(statuses.values()))
        finished = datetime.now(UTC)
        self.store.update_experiment_status(experiment_id, status, finished)
        return ExperimentExecutionSummary(
            experiment_id=experiment_id,
            status=status,
            run_statuses=statuses,
            failure_reasons=failures,
            finished_at=finished,
        )

    def submit_experiment_async(
        self,
        experiment_id: str,
        requests: list[SimulationRunRequest],
    ) -> Future[ExperimentExecutionSummary]:
        inputs = [request.model_copy(deep=True) for request in requests]
        return self.pool.submit(self.execute_experiment_sync, experiment_id, inputs)

    def shutdown(self, wait: bool = True) -> None:
        self.pool.shutdown(wait=wait)
