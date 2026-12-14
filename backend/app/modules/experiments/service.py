"""Experiment preparation is transactional. Only the caller dispatches committed runs."""

import os
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from stat import S_ISREG
from typing import get_args

from app.integrations.agentsociety.base import resolve_run_dir
from app.integrations.agentsociety.schemas import (
    BusinessEvent,
    InputSnapshotData,
    MetricKey,
    MetricRecord,
    SimulationRunRequest,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..plans.models import PlanVersion
from ..plans.schemas import PlanDetail
from ..zpj_contracts import (
    AuthContext,
    ConfirmedModelReader,
    ConflictError,
    NotFoundError,
    Page,
    ValidationError,
)
from .models import Experiment, InputSnapshot, Run, RunMetric
from .schemas import (
    ComparisonQuery,
    ExperimentComparisonResponse,
    ExperimentCreateRequest,
    ExperimentDetail,
    ExperimentListQuery,
    ExperimentSummary,
    MyExperimentListQuery,
    RunCategoryBreakdown,
    RunComparisonSummary,
    RunProgress,
    RunStageDistribution,
    RunTrendSeries,
    SnapshotCreateRequest,
    SnapshotDetail,
    StageWorkloadItem,
)


def _summary(exp: Experiment, total: int, completed: int, failed: int) -> ExperimentSummary:
    return ExperimentSummary(
        id=exp.id,
        project_id=exp.project_id,
        model_version_id=exp.model_version_id,
        snapshot_id=exp.snapshot_id,
        baseline_plan_version_id=exp.baseline_plan_version_id,
        parent_experiment_id=exp.parent_experiment_id,
        title=exp.title,
        status=exp.status,
        total_runs=total,
        completed_runs=completed,
        failed_runs=failed,
        created_at=exp.created_at,
        finished_at=exp.finished_at,
    )


def _page(db: Session, query: MyExperimentListQuery, filters: list) -> Page[ExperimentSummary]:
    total = db.scalar(select(func.count()).select_from(Experiment).where(*filters))
    stmt = (
        select(
            Experiment,
            func.count(Run.id),
            func.count(Run.id).filter(Run.status == "completed"),
            func.count(Run.id).filter(Run.status == "failed"),
        )
        .outerjoin(Run, Run.experiment_id == Experiment.id)
        .where(*filters)
        .group_by(Experiment.id)
        .order_by(Experiment.created_at.desc(), Experiment.id.desc())
        .offset((query.page - 1) * query.page_size)
        .limit(query.page_size)
        .execution_options(populate_existing=True)
    )
    return Page[ExperimentSummary](
        items=[_summary(*row) for row in db.execute(stmt)],
        total=total,
        page=query.page,
        page_size=query.page_size,
    )


def _snapshot(db: Session, project_id: str, snapshot_id: str) -> InputSnapshot:
    snapshot = db.scalar(
        select(InputSnapshot).where(
            InputSnapshot.id == snapshot_id,
            InputSnapshot.project_id == project_id,
        )
    )
    if snapshot is None:
        raise NotFoundError()
    return snapshot


def _runs(db: Session, exp: Experiment):
    return db.execute(
        select(Run, PlanVersion.title, PlanVersion.version)
        .join(PlanVersion, PlanVersion.id == Run.plan_version_id)
        .where(Run.experiment_id == exp.id, PlanVersion.project_id == exp.project_id)
        .order_by(Run.is_baseline.desc(), PlanVersion.title, Run.id)
        .execution_options(populate_existing=True)
    ).all()


def _detail(exp: Experiment, snapshot: InputSnapshot, rows) -> ExperimentDetail:
    runs = [
        RunProgress(
            id=run.id,
            experiment_id=run.experiment_id,
            plan_version_id=run.plan_version_id,
            plan_title=title,
            plan_version=version,
            is_baseline=run.is_baseline,
            status=run.status,
            engine_run_id=run.engine_run_id,
            failure_reason=run.failure_reason,
            step_failures=run.step_failures,
            started_at=run.started_at,
            finished_at=run.finished_at,
        )
        for run, title, version in rows
    ]
    summary = _summary(
        exp,
        len(runs),
        sum(r.status == "completed" for r in runs),
        sum(r.status == "failed" for r in runs),
    )
    return ExperimentDetail(
        **summary.model_dump(),
        single_change=exp.single_change,
        runs=runs,
        snapshot=SnapshotDetail.model_validate(snapshot, from_attributes=True),
    )


@dataclass
class _Stage:
    count: int = 0
    samples: int = 0
    wait: float = 0
    work: float = 0
    ops: int = 0
    roles: set[str] = field(default_factory=set)

    def add(self, event: BusinessEvent) -> None:
        self.count += 1
        # A queue entry and its completion describe one wait, not two.
        self.samples += event.event_type != "review_queued"
        self.wait += event.wait_minutes
        self.work += event.work_minutes
        self.ops += event.human_ops
        if event.actor_role_id:
            self.roles.add(event.actor_role_id)

    def item(self, stage: str) -> StageWorkloadItem:
        return StageWorkloadItem(
            stage=stage,
            event_count=self.count,
            total_wait_minutes=self.wait,
            avg_wait_minutes=self.wait / self.samples if self.samples else 0,
            total_work_minutes=self.work,
            human_ops=self.ops,
            actor_roles=sorted(self.roles),
        )


def _stages(
    project_id: str, run: Run, query: ComparisonQuery
) -> tuple[list[StageWorkloadItem], str | None]:
    if run.status != "completed":
        return [], run.failure_reason or "运行尚未完成"
    if not run.replay_path or not run.run_dir:
        return [], "没有可读取的业务回放"
    try:
        directory = Path(run.run_dir)
        replay = Path(run.replay_path)
        # Only accept the worker's canonical project/experiment/run layout.
        if not directory.is_absolute() or directory.resolve() != directory:
            return [], "运行目录不安全"
        expected = resolve_run_dir(
            directory.parent.parent.parent, project_id, run.experiment_id, run.id
        )
        if directory != expected or replay != expected / "events.jsonl" or replay.is_symlink():
            return [], "回放路径不符合安全要求或格式不支持"
        stages = defaultdict(_Stage)
        # Refuse links again at open time. Never block on an unexpected FIFO.
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(replay, flags), "rb") as stream:
            if not S_ISREG(os.fstat(stream.fileno()).st_mode):
                return [], "回放路径不是普通文件"
            for line in stream:
                event = BusinessEvent.model_validate_json(line)
                if query.time_bucket not in (None, "ALL", event.time_bucket):
                    continue
                if query.business_category not in (None, "ALL", event.business_category):
                    continue
                stages[event.stage].add(event)
    except FileNotFoundError:
        return [], "回放文件不存在"
    except (OSError, RuntimeError, ValueError, ValidationError):
        return [], "回放文件不可读或事件格式异常"
    if not stages:
        return [], "当前筛选范围内没有业务事件"
    return [stages[key].item(key) for key in sorted(stages)], None


def _time_key(bucket: str):
    # H100 must follow H99 even though the string sort order is reversed.
    return (
        (0, int(bucket[1:])) if bucket.startswith("H") and bucket[1:].isdecimal() else (1, bucket)
    )


class ExperimentService:
    def __init__(self, auth: AuthContext, model_reader: ConfirmedModelReader):
        self.auth = auth
        self.model_reader = model_reader

    def _owned(self, db: Session, experiment_id: str) -> Experiment:
        user = self.auth.current_user
        exp = db.get(Experiment, experiment_id, populate_existing=True)
        if exp is None:
            raise NotFoundError()
        self.auth.assert_project_owner(exp.project_id, user.user_id)
        return exp

    def create_snapshot(
        self, db: Session, project_id: str, payload: SnapshotCreateRequest
    ) -> SnapshotDetail:
        self.auth.assert_project_owner(project_id, self.auth.current_user.user_id)
        self.model_reader.get_confirmed_model(project_id, payload.model_version_id)
        snapshot = InputSnapshot(
            project_id=project_id,
            model_version_id=payload.model_version_id,
            name=payload.name,
            conditions=payload.conditions.model_dump(mode="json"),
            seed=payload.conditions.seed,
        )
        db.add(snapshot)
        db.flush()
        return SnapshotDetail.model_validate(snapshot, from_attributes=True)

    def prepare_experiment(
        self,
        db: Session,
        project_id: str,
        payload: ExperimentCreateRequest,
    ) -> tuple[ExperimentDetail, list[SimulationRunRequest]]:
        self.auth.assert_project_owner(project_id, self.auth.current_user.user_id)
        model = self.model_reader.get_confirmed_model(project_id, payload.model_version_id)
        snapshot = _snapshot(db, project_id, payload.snapshot_id)
        if snapshot.model_version_id != model.id:
            raise ConflictError("plan_version_mismatch", "快照与实验的模型版本不匹配")
        plans = {
            p.id: p
            for p in db.scalars(
                select(PlanVersion)
                .where(
                    PlanVersion.project_id == project_id,
                    PlanVersion.id.in_(payload.plan_version_ids),
                )
                .execution_options(populate_existing=True)
            )
        }
        if len(plans) != len(payload.plan_version_ids):
            raise NotFoundError()
        if any(p.status != "frozen" for p in plans.values()):
            raise ConflictError("plan_version_mismatch", "仅已定版方案可提交运行")
        if any(p.model_version_id != model.id for p in plans.values()):
            raise ConflictError("plan_version_mismatch", "方案与实验的模型版本不匹配")

        exp = Experiment(
            project_id=project_id,
            model_version_id=model.id,
            snapshot_id=snapshot.id,
            baseline_plan_version_id=payload.baseline_plan_version_id,
            title=payload.title,
        )
        db.add(exp)
        db.flush()
        runs = [
            Run(
                experiment_id=exp.id,
                plan_version_id=key,
                is_baseline=key == exp.baseline_plan_version_id,
            )
            for key in payload.plan_version_ids
        ]
        db.add_all(runs)
        db.flush()
        conditions = InputSnapshotData.model_validate(snapshot.conditions)
        requests = [
            SimulationRunRequest(
                project_id=project_id,
                experiment_id=exp.id,
                run_id=run.id,
                model=model,
                plan=PlanDetail.model_validate(plans[run.plan_version_id], from_attributes=True),
                snapshot=conditions,
                is_baseline=run.is_baseline,
            )
            for run in runs
        ]
        return _detail(exp, snapshot, _runs(db, exp)), requests

    def list_project_experiments(
        self,
        db: Session,
        project_id: str,
        query: ExperimentListQuery,
    ) -> Page[ExperimentSummary]:
        self.auth.assert_project_owner(project_id, self.auth.current_user.user_id)
        filters = [Experiment.project_id == project_id]
        if query.status:
            filters.append(Experiment.status == query.status)
        if query.model_version_id:
            filters.append(Experiment.model_version_id == query.model_version_id)
        return _page(db, query, filters)

    def list_my_experiments(
        self, db: Session, query: MyExperimentListQuery
    ) -> Page[ExperimentSummary]:
        projects = self.auth.list_owned_project_ids(self.auth.current_user.user_id)
        if not projects:
            return Page[ExperimentSummary](
                items=[], total=0, page=query.page, page_size=query.page_size
            )
        filters = [Experiment.project_id.in_(projects)]
        if query.status == "running":
            filters.append(Experiment.status.in_(("queued", "running")))
        elif query.status:
            filters.append(Experiment.status == query.status)
        return _page(db, query, filters)

    def get_experiment(self, db: Session, experiment_id: str) -> ExperimentDetail:
        exp = self._owned(db, experiment_id)
        return _detail(exp, _snapshot(db, exp.project_id, exp.snapshot_id), _runs(db, exp))

    def get_comparison(
        self, db: Session, experiment_id: str, query: ComparisonQuery
    ) -> ExperimentComparisonResponse:
        exp = self._owned(db, experiment_id)
        rows = _runs(db, exp)
        completed = [run.id for run, _, _ in rows if run.status == "completed"]
        by_run = defaultdict(list)
        buckets, categories = set(), set()
        for metric in db.scalars(select(RunMetric).where(RunMetric.run_id.in_(completed))):
            by_run[metric.run_id].append(MetricRecord.model_validate(metric, from_attributes=True))
            buckets.add(metric.time_bucket)
            categories.add(metric.business_category)
        result = ExperimentComparisonResponse(
            experiment_id=exp.id,
            project_id=exp.project_id,
            model_version_id=exp.model_version_id,
            snapshot_id=exp.snapshot_id,
            status=exp.status,
            baseline_plan_version_id=exp.baseline_plan_version_id,
            available_time_buckets=sorted(buckets - {"ALL"}, key=_time_key),
            available_business_categories=sorted(categories - {"ALL"}),
            summary=[],
            trends=[],
            category_breakdown=[],
            stage_distribution=[],
        )
        order = get_args(MetricKey)
        for run, title, version in rows:
            common = {
                "run_id": run.id,
                "plan_version_id": run.plan_version_id,
                "plan_title": title,
                "status": run.status,
            }
            metrics = sorted(
                by_run[run.id],
                key=lambda m: (
                    _time_key(m.time_bucket),
                    m.business_category,
                    order.index(m.metric_key),
                ),
            )
            result.summary.append(
                RunComparisonSummary(
                    **common,
                    plan_version=version,
                    is_baseline=run.is_baseline,
                    failure_reason=run.failure_reason,
                    step_failures=run.step_failures,
                    metrics=[m for m in metrics if m.time_bucket == m.business_category == "ALL"],
                )
            )
            result.trends.append(
                RunTrendSeries(
                    **common,
                    metrics=[
                        m
                        for m in metrics
                        if m.time_bucket != "ALL"
                        and m.business_category == (query.business_category or "ALL")
                    ],
                )
            )
            result.category_breakdown.append(
                RunCategoryBreakdown(
                    **common,
                    metrics=[
                        m
                        for m in metrics
                        if m.business_category != "ALL"
                        and m.time_bucket == (query.time_bucket or "ALL")
                    ],
                )
            )
            stages, note = _stages(exp.project_id, run, query)
            result.stage_distribution.append(
                RunStageDistribution(**common, stages=stages, note=note)
            )
        return result
