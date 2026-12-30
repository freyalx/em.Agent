from decimal import Decimal
from pathlib import Path

import pytest
from app.integrations.agentsociety.schemas import MetricRecord
from app.modules.experiments.models import Experiment, InputSnapshot, Run, RunMetric
from app.modules.experiments.schemas import (
    ComparisonQuery,
    ExperimentCreateRequest,
    ExperimentListQuery,
    MyExperimentListQuery,
    SnapshotCreateRequest,
)
from app.modules.plans.models import PlanVersion
from app.modules.zpj_contracts import ConflictError, NotFoundError, UnauthorizedError
from pydantic import ValidationError as SchemaError
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

PROJECT = "project-a"


def submit(db, service, selection, worker, background=False):
    detail, requests = service.prepare_experiment(db, PROJECT, selection)
    assert detail.status == "queued" and all(r.status == "queued" for r in detail.runs)
    db.commit()
    if background:
        result = worker.submit_experiment_async(detail.id, requests).result(timeout=10)
    else:
        result = worker.execute_experiment_sync(detail.id, requests)
    final = service.get_experiment(db, detail.id)
    assert final.status == result.status
    assert final.finished_at == result.finished_at and final.finished_at.tzinfo is not None
    return final, service.get_comparison(db, detail.id, ComparisonQuery())


def test_snapshot_freezes_inputs(db, service, conditions):
    payload = SnapshotCreateRequest(model_version_id="refund-v1", conditions=conditions)
    detail = service.create_snapshot(db, PROJECT, payload)
    assert detail.seed == 42 and detail.created_at.tzinfo
    conditions.workloads[0].count = 0
    detail.conditions.workloads.clear()
    db.commit()
    assert db.get(InputSnapshot, detail.id).conditions["workloads"][0]["count"] == 80
    payload.model_version_id = "refund-draft"
    with pytest.raises(ConflictError) as caught:
        service.create_snapshot(db, PROJECT, payload)
    assert caught.value.body.code == "model_unconfirmed"
    payload.model_version_id = "refund-b"
    with pytest.raises(NotFoundError):
        service.create_snapshot(db, PROJECT, payload)


def test_prepare_is_flush_only_and_can_roll_back(db, sessions, service, selection):
    detail, jobs = service.prepare_experiment(db, PROJECT, selection)
    assert len(jobs) == detail.total_runs == 3
    assert all(
        job.snapshot == detail.snapshot.conditions and job.model.id == detail.model_version_id
        for job in jobs
    )
    assert [job.plan.id for job in jobs] == selection.plan_version_ids
    assert [job.is_baseline for job in jobs] == [True, False, False]
    assert all(r.started_at is None and r.finished_at is None for r in detail.runs)
    with sessions() as other:
        assert other.get(Experiment, detail.id) is None
    db.rollback()
    assert (
        db.get(Experiment, detail.id) is None
        and db.scalar(select(func.count()).select_from(Run)) == 0
    )


@pytest.mark.parametrize(
    ("table", "changes", "error"),
    [
        (PlanVersion, {"status": "draft", "version": None}, ConflictError),
        (PlanVersion, {"model_version_id": "refund-v2"}, ConflictError),
        (InputSnapshot, {"model_version_id": "refund-v2"}, ConflictError),
        (PlanVersion, {"project_id": "project-b"}, NotFoundError),
        (InputSnapshot, {"project_id": "project-b"}, NotFoundError),
    ],
)
def test_cross_object_validation(db, service, selection, table, changes, error):
    key = selection.snapshot_id if table is InputSnapshot else selection.plan_version_ids[1]
    db.execute(update(table).where(table.id == key).values(**changes))
    with pytest.raises(error) as caught:
        service.prepare_experiment(db, PROJECT, selection)
    if error is ConflictError:
        assert caught.value.body.code == "plan_version_mismatch"
    assert db.scalar(select(func.count()).select_from(Experiment)) == 0


@pytest.mark.parametrize(("ids", "baseline"), [([], None), (["p", "p"], None), (["p"], "other")])
def test_invalid_plan_selection(ids, baseline):
    with pytest.raises(SchemaError):
        ExperimentCreateRequest(
            model_version_id="m",
            snapshot_id="s",
            plan_version_ids=ids,
            baseline_plan_version_id=baseline,
        )


@pytest.mark.parametrize("background", [False, True])
def test_persist_three_runs(db, service, worker, selection, background):
    detail, result = submit(db, service, selection, worker, background)
    assert (detail.status, detail.total_runs, detail.completed_runs, detail.failed_runs) == (
        "completed",
        3,
        3,
        0,
    )
    assert all(r.started_at.tzinfo and r.started_at <= r.finished_at for r in detail.runs)
    assert result.available_business_categories == ["售后"]
    assert result.available_time_buckets[:2] == ["H00", "H01"]
    assert len(result.summary) == 3 and all(len(s.metrics) == 5 for s in result.summary)
    assert all(
        m.time_bucket == m.business_category == "ALL" for s in result.summary for m in s.metrics
    )
    assert [
        next(m.value for m in s.metrics if m.metric_key == "relative_human_load")
        for s in result.summary
    ] == [1, 0.9, 0.9]
    assert all(
        m.business_category == "ALL" and m.time_bucket != "ALL"
        for r in result.trends
        for m in r.metrics
    )
    assert all(
        len(r.metrics) == 5
        and all(m.time_bucket == "ALL" and m.business_category == "售后" for m in r.metrics)
        for r in result.category_breakdown
    )
    reviews = {
        r.plan_title: s for r in result.stage_distribution for s in r.stages if s.stage == "review"
    }
    assert reviews["B"].avg_wait_minutes == pytest.approx(136.40078444)
    assert reviews["C"].avg_wait_minutes == pytest.approx(1.21907495)
    assert reviews["B"].actor_roles == ["finance"] and reviews["B"].human_ops == 80
    assert reviews["B"].total_work_minutes == 400 and reviews["B"].event_count == 160
    assert (
        db.scalar(
            select(func.count())
            .select_from(RunMetric)
            .where(RunMetric.time_bucket == "ALL", RunMetric.business_category == "ALL")
        )
        == 15
    )
    assert isinstance(
        db.scalar(select(RunMetric.value).where(RunMetric.value.is_not(None))), Decimal
    )
    assert service.list_my_experiments(db, MyExperimentListQuery(status="running")).total == 0
    page = service.list_project_experiments(db, PROJECT, ExperimentListQuery(status="completed"))
    assert page.items[0].completed_runs == 3


@pytest.mark.parametrize("failed_index", [0, 1])
def test_partial_failure_preserves_siblings(db, service, worker, adapter, selection, failed_index):
    adapter.fail_plan_ids = {selection.plan_version_ids[failed_index]}
    detail, result = submit(db, service, selection, worker, True)
    assert (detail.status, detail.completed_runs, detail.failed_runs) == ("partial_failed", 2, 1)
    failed = detail.runs[failed_index]
    assert failed.status == "failed" and "故障注入" in failed.failure_reason
    for summary, distribution in zip(result.summary, result.stage_distribution, strict=True):
        if summary.run_id == failed.id:
            assert summary.failure_reason == failed.failure_reason and not summary.metrics
            assert not distribution.stages and distribution.note
            continue
        assert len(summary.metrics) == 5 and distribution.stages
        for metric in summary.metrics:
            if failed_index == 0 and metric.metric_key == "relative_human_load":
                assert metric.value is None and "基线" in metric.missing_reason
            else:
                assert metric.value is not None


def test_missing_price_persisted(service, db, selection, worker, conditions):
    conditions.unit_costs.human_hourly_cost = None
    selection.snapshot_id = service.create_snapshot(
        db, PROJECT, SnapshotCreateRequest(model_version_id="refund-v1", conditions=conditions)
    ).id
    _, result = submit(db, service, selection, worker)
    for row in result.summary:
        cost = next(m for m in row.metrics if m.metric_key == "operating_cost")
        assert cost.value is None and "人工单价" in cost.missing_reason
    assert (
        db.scalar(
            select(func.count())
            .select_from(RunMetric)
            .where(RunMetric.metric_key == "operating_cost", RunMetric.value.is_(None))
        )
        >= 3
    )


def test_metric_replacement_is_atomic(db, sessions, service, selection, store):
    detail, _ = service.prepare_experiment(db, PROJECT, selection)
    db.commit()
    key = detail.runs[0].id
    metric = MetricRecord(
        metric_key="human_operations",
        time_bucket="ALL",
        business_category="ALL",
        value=2,
        unit="ops",
        sample_count=1,
        calculation_basis="sum",
    )
    store.save_run_metrics(key, [metric])
    metric.value = 3
    store.save_run_metrics(key, [metric])
    metric.value = 4
    with pytest.raises(IntegrityError):
        store.save_run_metrics(key, [metric, metric])
    with sessions() as other:
        assert other.scalars(select(RunMetric.value)).all() == [Decimal("3.000000")]


@pytest.mark.parametrize("issue", ["missing", "symlink", "directory_link", "invalid", "other_run"])
def test_unsafe_or_unavailable_replay_is_local_to_one_run(
    db, service, selection, worker, issue, tmp_path
):
    detail, _ = submit(db, service, selection, worker)
    run = db.get(Run, detail.runs[0].id)
    path = Path(run.replay_path)
    if issue == "missing":
        path.unlink()
    elif issue == "symlink":
        path.rename(tmp_path / "outside")
        path.symlink_to(tmp_path / "outside")
    elif issue == "directory_link":
        path.parent.rename(tmp_path / "moved")
        path.parent.symlink_to(tmp_path / "moved", target_is_directory=True)
    elif issue == "invalid":
        path.write_text("bad json")
    else:
        run.replay_path = db.get(Run, detail.runs[1].id).replay_path
        db.commit()
    result = service.get_comparison(db, detail.id, ComparisonQuery())
    assert result.stage_distribution[0].note and not result.stage_distribution[0].stages
    assert result.stage_distribution[1].stages and len(result.summary[0].metrics) == 5


def test_paging_and_owner_scope(db, auth, service, selection):
    first, _ = service.prepare_experiment(db, PROJECT, selection)
    second, _ = service.prepare_experiment(db, PROJECT, selection)
    db.execute(update(Experiment).values(created_at=first.created_at))
    page = service.list_my_experiments(db, MyExperimentListQuery(status="running", page_size=1))
    assert page.total == 2 and page.items[0].id == max(first.id, second.id)
    assert (
        service.list_project_experiments(db, PROJECT, ExperimentListQuery(status="running")).total
        == 0
    )
    assert (
        service.list_project_experiments(
            db, PROJECT, ExperimentListQuery(model_version_id="refund-v2")
        ).total
        == 0
    )
    assert service.list_my_experiments(db, MyExperimentListQuery(status="queued")).total == 2
    auth.switch_user("B")
    auth._owners.clear()
    assert service.list_my_experiments(db, MyExperimentListQuery()).items == []
    with pytest.raises(NotFoundError):
        auth.list_owned_project_ids("A")
    auth.switch_user(None)
    with pytest.raises(UnauthorizedError):
        service.list_my_experiments(db, MyExperimentListQuery())


@pytest.mark.parametrize(
    "changes",
    [
        {"parent_experiment_id": "self", "single_change": {"path": "capacity"}},
        {"parent_experiment_id": "self", "single_change": None},
        {"single_change": {"path": "capacity"}},
        {"status": "invalid"},
    ],
)
def test_experiment_check_constraints(db, service, selection, changes):
    detail, _ = service.prepare_experiment(db, PROJECT, selection)
    if changes.get("parent_experiment_id") == "self":
        changes["parent_experiment_id"] = detail.id
    with pytest.raises(IntegrityError):
        db.execute(update(Experiment).where(Experiment.id == detail.id).values(**changes))


@pytest.mark.parametrize(
    ("value", "reason", "count"),
    [
        (None, None, 1),
        (None, "   ", 1),
        (3, "缺失", 1),
        (0, None, -1),
    ],
)
def test_database_rejects_invalid_metrics(db, service, selection, value, reason, count):
    detail, _ = service.prepare_experiment(db, PROJECT, selection)
    db.add(
        RunMetric(
            run_id=detail.runs[0].id,
            metric_key="human_operations",
            time_bucket="ALL",
            business_category="ALL",
            value=value,
            missing_reason=reason,
            sample_count=count,
            unit="ops",
            calculation_basis="sum",
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()


def test_database_enforces_run_uniqueness(db, service, selection):
    detail, _ = service.prepare_experiment(db, PROJECT, selection)
    db.add(Run(experiment_id=detail.id, plan_version_id=detail.runs[0].plan_version_id))
    with pytest.raises(IntegrityError):
        db.flush()


def test_run_without_baseline_and_empty_workload(db, service, worker, selection, conditions):
    conditions.workloads.clear()
    selection.snapshot_id = service.create_snapshot(
        db, PROJECT, SnapshotCreateRequest(model_version_id="refund-v1", conditions=conditions)
    ).id
    selection.baseline_plan_version_id = None
    selection.plan_version_ids = selection.plan_version_ids[:1]
    detail, result = submit(db, service, selection, worker)
    assert detail.completed_runs == 1 and not detail.runs[0].is_baseline
    assert len(result.summary[0].metrics) == 5
    assert all(m.value is None and m.missing_reason for m in result.summary[0].metrics)
    assert not result.stage_distribution[0].stages and result.stage_distribution[0].note


def test_two_experiments_run_in_parallel(service, db, selection, worker):
    jobs = [service.prepare_experiment(db, PROJECT, selection) for _ in range(2)]
    db.commit()
    futures = [worker.submit_experiment_async(detail.id, requests) for detail, requests in jobs]
    assert all(f.result(timeout=10).status == "completed" for f in futures)
    pages = service.list_my_experiments(db, MyExperimentListQuery(status="completed"))
    assert pages.total == 2 and all(row.completed_runs == 3 for row in pages.items)
    paths = db.scalars(select(Run.replay_path)).all()
    assert len(set(paths)) == 6 and all(Path(path).is_file() for path in paths)


def test_mark_run_completed_preserves_step_errors(db, store, service, selection):
    detail, _ = service.prepare_experiment(db, PROJECT, selection)
    db.commit()
    key = detail.runs[0].id
    store.mark_run_failed(key, "旧错误", detail.created_at)
    store.mark_run_running(key, "external", "directory", detail.created_at)
    store.mark_run_completed(key, None, ["s4"], detail.created_at)
    run = service.get_experiment(db, detail.id).runs[0]
    assert run.status == "completed" and run.failure_reason is None
    assert run.step_failures == ["s4"] and run.engine_run_id == "external"
