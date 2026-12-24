"""Experiment preparation is transactional. Only the caller dispatches committed runs."""

import json
from collections import defaultdict
from typing import cast, get_args

from app.algorithms.allocation import staffed_minutes
from app.integrations.agentsociety.schemas import (
    BusinessEvent,
    InputSnapshotData,
    MetricKey,
    MetricRecord,
    SimulationRunRequest,
)
from app.workers.runner import SimulationWorker
from pydantic import JsonValue
from pydantic import ValidationError as SchemaError
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..plans.models import PlanVersion, utcnow
from ..plans.schemas import PlanConfig, PlanCreateRequest, PlanDetail
from ..plans.service import PlanService, _freeze_issues
from ..zpj_contracts import (
    AuthContext,
    ConfirmedModel,
    ConfirmedModelReader,
    ConflictError,
    ContractError,
    ExperimentTarget,
    Id,
    NotFoundError,
    Page,
    RetestActionResult,
    ValidationError,
)
from .calibration import check_manual
from .models import Experiment, InputSnapshot, Run, RunMetric
from .replay import ReplayUnavailable, execution_info, iter_run_events
from .schemas import (
    ComparisonQuery,
    ExperimentComparisonResponse,
    ExperimentCreateRequest,
    ExperimentDetail,
    ExperimentListQuery,
    ExperimentSummary,
    MyExperimentListQuery,
    RetestCreateRequest,
    RunCategoryBreakdown,
    RunComparisonSummary,
    RunEventsQuery,
    RunProgress,
    RunStageDistribution,
    RunTrendSeries,
    SingleChangeSpec,
    SnapshotCreateRequest,
    SnapshotDetail,
)
from .workload import ShiftWorkload, summarize_stages


def _summary(
    exp: Experiment, total: int, completed: int, failed: int
) -> ExperimentSummary:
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


def _page(
    db: Session, query: MyExperimentListQuery, filters: list
) -> Page[ExperimentSummary]:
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
            execution=execution_info(exp.project_id, run),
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


def _time_key(bucket: str):
    # H100 must follow H99 even though the string sort order is reversed.
    return (
        (0, int(bucket[1:]))
        if bucket.startswith("H") and bucket[1:].isdecimal()
        else (1, bucket)
    )


def _frozen_plans(
    db: Session, project_id: str, model_id: str, ids: list[str]
) -> dict[str, PlanVersion]:
    plans = {
        p.id: p
        for p in db.scalars(
            select(PlanVersion)
            .where(
                PlanVersion.project_id == project_id,
                PlanVersion.id.in_(ids),
            )
            .execution_options(populate_existing=True)
        )
    }
    if len(plans) != len(ids):
        raise NotFoundError()
    if any(p.status != "frozen" for p in plans.values()):
        raise ConflictError("plan_version_mismatch", "仅已定版方案可提交运行")
    if any(p.model_version_id != model_id for p in plans.values()):
        raise ConflictError("plan_version_mismatch", "方案与实验的模型版本不匹配")
    return plans


def _run_requests(
    db: Session,
    exp: Experiment,
    runs: list[Run],
    model: ConfirmedModel,
    plans: dict[str, PlanVersion],
    snapshot: InputSnapshot,
) -> list[SimulationRunRequest]:
    conditions = InputSnapshotData.model_validate(snapshot.conditions)
    source = None
    if exp.parent_experiment_id and exp.baseline_plan_version_id and exp.single_change:
        # Only a completed run of the same immutable plan in the actual parent
        # experiment is eligible. No source ID or path comes from the client.
        source = db.scalar(
            select(Run.id)
            .join(Experiment, Run.experiment_id == Experiment.id)
            .where(
                Experiment.id == exp.parent_experiment_id,
                Experiment.project_id == exp.project_id,
                Experiment.model_version_id == exp.model_version_id,
                Experiment.snapshot_id == exp.snapshot_id,
                Experiment.status == "completed",
                Run.plan_version_id == exp.baseline_plan_version_id,
                Run.status == "completed",
            )
        )
    return [
        SimulationRunRequest(
            project_id=exp.project_id,
            experiment_id=exp.id,
            run_id=run.id,
            model=model,
            plan=PlanDetail.model_validate(
                plans[run.plan_version_id], from_attributes=True
            ),
            snapshot=conditions,
            is_baseline=run.is_baseline,
            reuse_baseline=(exp.parent_experiment_id, source)
            if run.is_baseline and source
            else None,
        )
        for run in runs
    ]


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
        model = self.model_reader.get_confirmed_model(
            project_id, payload.model_version_id
        )
        snapshot = _snapshot(db, project_id, payload.snapshot_id)
        prepared = snapshot.conditions.get("extra_conditions", {}).get("prepared_for")
        if prepared is not None and prepared != sorted(payload.plan_version_ids):
            raise ValidationError(message="方案选择已改变，请重新整理运行条件")
        if snapshot.model_version_id != model.id:
            raise ConflictError("plan_version_mismatch", "快照与实验的模型版本不匹配")
        return self._prepare(db, project_id, payload, model, snapshot)

    def _prepare(
        self,
        db: Session,
        project_id: str,
        payload: ExperimentCreateRequest,
        model: ConfirmedModel,
        snapshot: InputSnapshot,
        *,
        parent_id: str | None = None,
        change: dict | None = None,
    ) -> tuple[ExperimentDetail, list[SimulationRunRequest]]:
        plans = _frozen_plans(db, project_id, model.id, payload.plan_version_ids)
        extra = snapshot.conditions.get("extra_conditions", {})
        if set(extra.get("role_calendars", {})) - model.capacities.keys():
            raise ValidationError(message="排班岗位与已确认模型不一致，请核对岗位编号")
        for plan in plans.values():
            capacities = model.capacities | plan.config.get("role_capacities", {})
            for role, calendar in extra.get("role_calendars", {}).items():
                if max(calendar.get("staffing") or [0]) > capacities[role]:
                    raise ValidationError(
                        message=f"{role} 的排班人数超过方案容量，请先调整排班"
                    )
                if (
                    change
                    and calendar.get("staffing")
                    and change["path"] == f"role_capacities.{role}"
                ):
                    raise ValidationError(
                        message="已指定逐段人数，请修改实际在岗时段并新建对照，不能只改岗位总人数"
                    )
        if "calibration" in extra:
            history = extra.get("history")
            if (
                not isinstance(history, dict)
                or not payload.baseline_plan_version_id
                or history.get("plan_version_id") != payload.baseline_plan_version_id
            ):
                raise ValidationError(message="回测参照方案改变，请重新校准")
            check_manual(
                plans.values(),
                {w["task_type"] for w in snapshot.conditions["workloads"]},
            )
        exp = Experiment(
            project_id=project_id,
            model_version_id=model.id,
            snapshot_id=snapshot.id,
            baseline_plan_version_id=payload.baseline_plan_version_id,
            title=payload.title,
            parent_experiment_id=parent_id,
            single_change=change,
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
        requests = _run_requests(db, exp, runs, model, plans, snapshot)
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
        return _detail(
            exp, _snapshot(db, exp.project_id, exp.snapshot_id), _runs(db, exp)
        )

    def get_comparison(
        self, db: Session, experiment_id: str, query: ComparisonQuery
    ) -> ExperimentComparisonResponse:
        exp = self._owned(db, experiment_id)
        rows = _runs(db, exp)
        completed = [run.id for run, _, _ in rows if run.status == "completed"]
        by_run = defaultdict(list)
        buckets, categories = set(), set()
        for metric in db.scalars(
            select(RunMetric).where(RunMetric.run_id.in_(completed))
        ):
            by_run[metric.run_id].append(
                MetricRecord.model_validate(metric, from_attributes=True)
            )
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
        inputs = None
        if (
            completed
            and query.business_category in (None, "ALL")
            and query.time_bucket in (None, "ALL")
        ):
            # Use the frozen version and the original arrival window. Never
            # attribute a full shift to an individual category or time bucket.
            raw = _snapshot(db, exp.project_id, exp.snapshot_id)
            inputs = InputSnapshotData.model_validate(raw.conditions)
            model = self.model_reader.get_confirmed_model(
                exp.project_id, exp.model_version_id
            )
            versions = _frozen_plans(
                db,
                exp.project_id,
                exp.model_version_id,
                [r.plan_version_id for r, _, _ in rows],
            )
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
                    metrics=[
                        m
                        for m in metrics
                        if m.time_bucket == m.business_category == "ALL"
                    ],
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
            labor = (
                ShiftWorkload(inputs.horizon_minutes)
                if inputs and run.status == "completed"
                else None
            )
            stages, note = summarize_stages(exp.project_id, run, query, labor)
            staffing = None
            if labor and not note:
                config = versions[run.plan_version_id].config
                staff = model.capacities | config.get("role_capacities", {})
                calendars = inputs.extra_conditions.get("role_calendars", {})
                scheduled = sum(
                    staffed_minutes(calendars.get(role), n, inputs.horizon_minutes)
                    for role, n in staff.items()
                )
                staffing = labor.estimate(
                    sum(staff.values()), inputs.unit_costs, scheduled
                )
            result.stage_distribution.append(
                RunStageDistribution(
                    **common, stages=stages, note=note, staffing=staffing
                )
            )
        return result

    def list_run_events(
        self, db: Session, run_id: str, query: RunEventsQuery
    ) -> Page[BusinessEvent]:
        user = self.auth.current_user
        row = db.execute(
            select(Run, Experiment.project_id)
            .join(Experiment, Run.experiment_id == Experiment.id)
            .where(Run.id == run_id)
            .execution_options(populate_existing=True)
        ).one_or_none()
        if row is None:
            raise NotFoundError()
        run, project_id = row
        self.auth.assert_project_owner(project_id, user.user_id)
        filters = query.model_dump(exclude={"page", "page_size"}, exclude_none=True)
        try:
            events = [
                e
                for e in iter_run_events(project_id, run)
                if all(getattr(e, key) == value for key, value in filters.items())
            ]
        except ReplayUnavailable:
            events = []
        events.sort(key=lambda e: e.seq)
        start = (query.page - 1) * query.page_size
        return Page[BusinessEvent](
            items=events[start : start + query.page_size],
            total=len(events),
            page=query.page,
            page_size=query.page_size,
        )

    def prepare_retest(
        self, db: Session, parent_experiment_id: str, payload: RetestCreateRequest
    ) -> tuple[ExperimentDetail, list[SimulationRunRequest]]:
        parent = self._owned(db, parent_experiment_id)
        project = parent.project_id
        model = self.model_reader.get_confirmed_model(project, parent.model_version_id)
        base_id = payload.base_plan_version_id
        if not db.scalar(
            select(Run.id).where(
                Run.experiment_id == parent.id, Run.plan_version_id == base_id
            )
        ):
            raise ConflictError("plan_version_mismatch", "原方案不属于父实验")
        snapshot = _snapshot(db, project, parent.snapshot_id)
        if snapshot.model_version_id != model.id:
            raise ConflictError("plan_version_mismatch", "父实验的模型与快照不匹配")
        candidate_id = payload.candidate_plan_version_id
        if candidate_id == base_id:
            raise _violation("候选方案与原方案不能是同一版本")
        ids = [base_id] if candidate_id is None else [base_id, candidate_id]
        plans = _frozen_plans(db, project, model.id, ids)
        base = plans[base_id]
        change = payload.single_change
        config = _changed_config(base, model, change, candidate_id is not None)
        if candidate_id is None:
            # Reuse the same draft validation, series lock and version allocator as manual saves.
            service = PlanService(self.auth, self.model_reader)
            draft = service.create_plan(
                db,
                project,
                PlanCreateRequest(
                    previous_version_id=base.id,
                    title=payload.plan_title,
                    config=config,
                    change_note=payload.change_note,
                ),
            )
            candidate_id = service.freeze_plan(db, draft.id).id
        else:
            # The entire candidate must equal the base with exactly the specified leaf replaced.
            actual = PlanConfig.model_validate(plans[candidate_id].config).model_dump(
                mode="json"
            )
            if change.path.startswith("role_capacities."):
                role = change.path.split(".")[1]
                actual["role_capacities"].setdefault(
                    role, model.capacities.get(role, 0)
                )
            if json.dumps(actual, sort_keys=True) != json.dumps(
                config.model_dump(mode="json"), sort_keys=True
            ):
                raise _violation("候选方案必须且只能包含声明的这一处改动")

        baseline = parent.baseline_plan_version_id if payload.keep_baseline else None
        if payload.compare_with_source:
            baseline = base_id
        if baseline == candidate_id:
            baseline = None
        selection = ExperimentCreateRequest(
            model_version_id=model.id,
            snapshot_id=snapshot.id,
            plan_version_ids=[candidate_id] + ([baseline] if baseline else []),
            baseline_plan_version_id=baseline,
            title=payload.title,
        )
        return self._prepare(
            db,
            project,
            selection,
            model,
            snapshot,
            parent_id=parent.id,
            change=change.model_dump(mode="json"),
        )

    def build_run_requests(
        self, db: Session, experiment_id: str
    ) -> list[SimulationRunRequest]:
        exp = self._owned(db, experiment_id)
        model = self.model_reader.get_confirmed_model(
            exp.project_id, exp.model_version_id
        )
        snapshot = _snapshot(db, exp.project_id, exp.snapshot_id)
        runs = list(
            db.scalars(
                select(Run)
                .where(Run.experiment_id == exp.id)
                .order_by(Run.is_baseline.desc(), Run.id)
                .execution_options(populate_existing=True)
            )
        )
        if (
            exp.status != "queued"
            or not runs
            or any(run.status != "queued" for run in runs)
        ):
            raise ConflictError("plan_version_mismatch", "仅可派发尚未启动的排队实验")
        if snapshot.model_version_id != model.id:
            raise ConflictError("plan_version_mismatch", "快照与实验的模型版本不匹配")
        plans = _frozen_plans(
            db, exp.project_id, model.id, [r.plan_version_id for r in runs]
        )
        return _run_requests(db, exp, runs, model, plans, snapshot)

    def apply_retest_action(
        self,
        db: object,
        *,
        project_id: Id,
        user_id: Id,
        experiment_id: Id,
        final_value: JsonValue,
        action_id: Id,
    ) -> RetestActionResult:
        """The caller locks the card, replays any receipt, and dispatches only after commit."""
        if self.auth.current_user.user_id != user_id:
            raise NotFoundError()
        self.auth.assert_project_owner(project_id, user_id)
        session = cast(Session, db)
        if (
            session.scalar(
                select(Experiment.project_id).where(Experiment.id == experiment_id)
            )
            != project_id
        ):
            raise NotFoundError()
        try:
            payload = RetestCreateRequest.model_validate(final_value)
        except SchemaError as exc:
            raise ValidationError(
                message="复验建议的最终值不符合单变量复验格式"
            ) from exc
        detail, _ = self.prepare_retest(session, experiment_id, payload)
        return RetestActionResult(
            action_id=action_id,
            status="applied",
            target=ExperimentTarget(type="experiment", id=detail.id),
        )


def _violation(message: str) -> ValidationError:
    return ValidationError("retest_single_change_violation", message)


def _changed_config(
    base: PlanVersion, model: ConfirmedModel, change: SingleChangeSpec, candidate: bool
) -> PlanConfig:
    data = PlanConfig.model_validate(base.config).model_dump(mode="json")
    group, *parts = change.path.split(".")
    key = parts[-1]
    if group == "role_capacities":
        target = data[group]
        current = target.get(key, model.capacities.get(key, 0))
    else:
        entries = data[group]
        if len(parts[0]) > len(str(len(entries))) or int(parts[0]) >= len(entries):
            raise _violation("改动路径的数组下标超出范围")
        target = entries[int(parts[0])]
        current = target[key]
    if current != change.old_value or isinstance(current, bool) != isinstance(
        change.old_value, bool
    ):
        if candidate:
            raise _violation("声明的原值与原方案不符")
        raise ConflictError(
            "plan_version_mismatch", "原值与原方案不符，请核对后重新提交"
        )
    target[key] = change.new_value
    try:
        config = PlanConfig.model_validate(data, strict=True)
    except SchemaError as exc:
        if candidate:
            raise _violation("声明的新值与受控字段类型不符") from exc
        raise ValidationError(
            "plan_validation_failed",
            "复验方案配置校验未通过",
            {"issues": [e["msg"] for e in exc.errors()]},
        ) from exc
    if config.model_dump(mode="json") != data:
        raise _violation("改动值在规范化后发生变化，请核对改动")
    if not candidate:
        issues = _freeze_issues(config, model)
        if issues:
            raise ValidationError(
                "plan_validation_failed", "方案校验未通过，无法定版", {"issues": issues}
            )
    return config


class _DispatchError(ContractError):
    status_code = 503


def dispatch_experiment(
    db: Session,
    worker: SimulationWorker,
    experiment_id: str,
    requests: list[SimulationRunRequest],
) -> None:
    """Dispatch only after the caller has committed the experiment and its runs."""
    try:
        worker.submit_experiment_async(experiment_id, requests)
    except RuntimeError as exc:
        # A closed executor cannot accept jobs. Do not leave an orphan queued forever.
        now = utcnow()
        reason = "后台执行器无法接收任务"
        db.execute(
            update(Run)
            .where(Run.experiment_id == experiment_id, Run.status == "queued")
            .values(status="failed", failure_reason=reason, finished_at=now)
        )
        db.execute(
            update(Experiment)
            .where(Experiment.id == experiment_id, Experiment.status == "queued")
            .values(status="failed", finished_at=now)
        )
        db.commit()
        raise _DispatchError(
            "dispatch_failed", reason, {"experiment_id": experiment_id}
        ) from exc
