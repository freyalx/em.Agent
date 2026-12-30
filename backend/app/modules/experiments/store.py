"""Each sessionmaker.begin() block commits on success, rolls back on error and closes."""

from datetime import UTC, datetime
from decimal import Decimal

from app.integrations.agentsociety.schemas import (
    ExperimentAggregateStatus,
    MetricRecord,
)
from sqlalchemy import delete, insert, select, update
from sqlalchemy.orm import Session, sessionmaker

from ..zpj_contracts import NotFoundError
from .models import Experiment, Run, RunMetric


class SqlAlchemyRunStore:
    def __init__(self, session_factory: sessionmaker[Session]):
        self.session_factory = session_factory

    def settle_interrupted_runs(self) -> int:
        """Single-server startup only. Don't replay external work without confirmation."""
        from app.workers.runner import aggregate_experiment_status

        count = 0
        now = datetime.now(UTC)
        with self.session_factory.begin() as db:
            pending = ("queued", "running")
            experiments = db.scalars(
                select(Experiment)
                .where(Experiment.status.in_(pending))
                .with_for_update()
            ).all()
            for experiment in experiments:
                runs = db.scalars(
                    select(Run)
                    .where(Run.experiment_id == experiment.id)
                    .with_for_update()
                ).all()
                for run in runs:
                    if run.status in pending:
                        run.status = "failed"
                        run.failure_reason = (
                            "服务重启中断了本次运行。可按原条件重新对比。"
                        )
                        run.finished_at = now
                        count += 1
                experiment.status = (
                    aggregate_experiment_status([r.status for r in runs])
                    if runs
                    else "failed"
                )
                experiment.finished_at = now
        return count

    def _update(self, model: type[Run] | type[Experiment], key: str, **values) -> None:
        with self.session_factory.begin() as db:
            if (
                db.scalar(
                    update(model)
                    .where(model.id == key)
                    .values(**values)
                    .returning(model.id)
                )
                is None
            ):
                raise NotFoundError()

    def mark_run_running(
        self, run_id: str, engine_run_id: str, run_dir: str, started_at: datetime
    ) -> None:
        self._update(
            Run,
            run_id,
            status="running",
            engine_run_id=engine_run_id,
            run_dir=run_dir,
            started_at=started_at,
            finished_at=None,
            failure_reason=None,
            replay_path=None,
            step_failures=[],
        )

    def save_run_metrics(self, run_id: str, metrics: list[MetricRecord]) -> None:
        rows = [
            metric.model_dump()
            | {
                "run_id": run_id,
                "value": (
                    Decimal(str(metric.value)) if metric.value is not None else None
                ),
            }
            for metric in metrics
        ]
        with self.session_factory.begin() as db:
            # Serialize concurrent replacement of the same set of slices on PostgreSQL.
            if (
                db.scalar(select(Run.id).where(Run.id == run_id).with_for_update())
                is None
            ):
                raise NotFoundError()
            db.execute(delete(RunMetric).where(RunMetric.run_id == run_id))
            if rows:
                db.execute(
                    insert(RunMetric), rows, execution_options={"render_nulls": True}
                )

    def mark_run_completed(
        self,
        run_id: str,
        replay_path: str | None,
        step_failures: list[str],
        finished_at: datetime,
    ) -> None:
        self._update(
            Run,
            run_id,
            status="completed",
            replay_path=replay_path,
            step_failures=step_failures,
            finished_at=finished_at,
            failure_reason=None,
        )

    def mark_run_failed(
        self, run_id: str, failure_reason: str, finished_at: datetime
    ) -> None:
        self._update(
            Run,
            run_id,
            status="failed",
            failure_reason=failure_reason,
            finished_at=finished_at,
        )

    def update_experiment_status(
        self,
        experiment_id: str,
        status: ExperimentAggregateStatus,
        finished_at: datetime | None,
    ) -> None:
        self._update(Experiment, experiment_id, status=status, finished_at=finished_at)
