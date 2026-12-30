"""在专用测试库运行，账号需有 CREATE SCHEMA 权限，禁止指向业务库。

TEST_POSTGRES_URL="postgresql+psycopg://..." pytest backend/tests/test_postgres_integration.py
"""

import os
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from threading import Barrier, Event
from time import monotonic, sleep
from uuid import uuid4

import pytest
from fastapi import FastAPI
from sqlalchemy import (
    Column,
    MetaData,
    Numeric,
    String,
    Table,
    create_engine,
    delete,
    event,
    func,
    inspect,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.schema import CreateSchema, DropSchema

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from agentsociety import scenario
from app.integrations.agentsociety.metrics import compute_run_metrics
from app.integrations.agentsociety.mock_adapter import MockSimulationAdapter
from app.modules.experiments.models import Experiment, InputSnapshot, Run, RunMetric
from app.modules.experiments.replay import iter_run_events
from app.modules.experiments.schemas import (
    ComparisonQuery,
    ExperimentCreateRequest,
    RetestCreateRequest,
    RunEventsQuery,
    SnapshotCreateRequest,
)
from app.modules.experiments.service import ExperimentService
from app.modules.experiments.store import SqlAlchemyRunStore
from app.modules.plans.models import PlansBase, PlanVersion
from app.modules.plans.schemas import PlanCreateRequest
from app.modules.plans.service import PlanService
from app.modules.reports import router as reports
from app.modules.reports.models import Finding, Report
from app.modules.reports.schemas import FindingCreateRequest, ReportCreateRequest
from app.modules.reports.service import ReportService
from app.modules.zpj_contracts import PageParams, ReportDetail, ReportPage
from app.workers.runner import SimulationWorker
from zpj_stubs import FakeAuthProvider, FakeConfirmedModelReader

del sys.path[:2]

PROJECT = "project-a"
MODEL = "refund-v1"


@pytest.fixture
def pg():
    url = os.environ.get("TEST_POSTGRES_URL")
    if not url:
        pytest.skip("未设置 TEST_POSTGRES_URL，跳过 PostgreSQL 实机集成测试")
    target = make_url(url)
    if target.drivername not in {"postgresql", "postgresql+psycopg"}:
        pytest.fail("TEST_POSTGRES_URL 需要 PostgreSQL 和 psycopg 3")
    engine = create_engine(
        target.set(drivername="postgresql+psycopg"), isolation_level="READ COMMITTED"
    )
    schema = f"zpj_pg_test_{uuid4().hex}"
    try:
        with engine.begin() as conn:
            conn.execute(CreateSchema(schema))

        # Each worker may get a different connection. Reapply even after rollbacks.
        @event.listens_for(engine, "begin")
        def isolate(conn):
            conn.exec_driver_sql(f'SET search_path TO "{schema}"')
            conn.exec_driver_sql("SET LOCAL lock_timeout = '15s'")
            assert conn.scalar(select(func.current_schema())) == schema

        try:
            # An explicit table schema would bypass search_path after the shared Base lands.
            if any(table.schema is not None for table in PlansBase.metadata.tables.values()):
                pytest.fail("检测到显式指定 Schema 的表，停止建表")
            PlansBase.metadata.create_all(engine)
            yield sessionmaker(engine)
        finally:
            event.remove(engine, "begin", isolate)
            with engine.begin() as conn:
                conn.execute(DropSchema(schema, if_exists=True, cascade=True))
    finally:
        engine.dispose()


def draft(key="p7"):
    return PlanVersion(
        id=key,
        project_id=PROJECT,
        model_version_id=MODEL,
        series_id="s",
        title="原值",
        revision=3,
        config=scenario().plan.config.model_dump(mode="json"),
    )


def seed_run(db):
    plan = draft()
    plan.status, plan.version = "frozen", 1
    conditions = scenario().snapshot
    snapshot = InputSnapshot(
        id="snap",
        project_id=PROJECT,
        model_version_id=MODEL,
        conditions=conditions.model_dump(mode="json"),
        seed=conditions.seed,
    )
    db.add_all([plan, snapshot])
    db.flush()
    db.add(
        Experiment(
            id="exp",
            project_id=PROJECT,
            model_version_id=MODEL,
            snapshot_id=snapshot.id,
            single_change=None,
        )
    )
    db.flush()
    db.add(Run(id="run", experiment_id="exp", plan_version_id=plan.id))
    db.flush()


def metric(value, reason=None):
    return RunMetric(
        id="m",
        run_id="run",
        metric_key="operating_cost",
        time_bucket="ALL",
        business_category="ALL",
        value=value,
        missing_reason=reason,
        unit="CNY",
        sample_count=80,
        calculation_basis="人工与 AI 成本",
    )


def report(run_ids):
    return Report(
        id="report",
        project_id=PROJECT,
        experiment_id="exp",
        title="退款复盘",
        body="# 退款复盘",
        run_ids=run_ids,
    )


@contextmanager
def rejected(db, sqlstate, constraint):
    # Only the rejected statement rolls back. Verify PG's actual error, not a Python guard.
    with pytest.raises(IntegrityError) as error, db.begin_nested():
        yield
        db.flush()
    assert error.value.orig.sqlstate == sqlstate
    assert error.value.orig.diag.constraint_name == constraint


def test_ddl_jsonb_and_numeric(pg):
    with pg.begin() as db:
        inspector = inspect(db.connection())
        schema = db.scalar(select(func.current_schema()))
        tables = {
            "plan_versions": {"config"},
            "input_snapshots": {"conditions"},
            "experiments": {"single_change"},
            "runs": {"step_failures"},
            "run_metrics": set(),
            "findings": {"evidence_ref"},
            "reports": {"run_ids"},
        }
        assert set(inspector.get_table_names(schema=schema)) == tables.keys()
        indexes, checks, unique = {}, set(), set()
        for table, json_fields in tables.items():
            columns = {c["name"]: c["type"] for c in inspector.get_columns(table, schema=schema)}
            assert {name for name, typ in columns.items() if isinstance(typ, JSONB)} == json_fields
            if table == "run_metrics":
                amount = columns["value"]
                assert isinstance(amount, Numeric) and (amount.precision, amount.scale) == (18, 6)
            assert inspector.get_pk_constraint(table, schema=schema)["constrained_columns"] == [
                "id"
            ]
            indexes.update({i["name"]: i for i in inspector.get_indexes(table, schema=schema)})
            checks.update(c["name"] for c in inspector.get_check_constraints(table, schema=schema))
            unique.update(c["name"] for c in inspector.get_unique_constraints(table, schema=schema))
            fks = inspector.get_foreign_keys(table, schema=schema)
            assert len(fks) == len(PlansBase.metadata.tables[table].foreign_keys)
            assert all(fk["options"].get("ondelete") == "RESTRICT" for fk in fks)
        assert (
            set(indexes)
            == {idx.name for t in PlansBase.metadata.tables.values() for idx in t.indexes} | unique
        )
        frozen = indexes["uq_plan_versions_series_frozen_version"]
        assert frozen["unique"] and "frozen" in frozen["dialect_options"]["postgresql_where"]
        assert frozen["column_names"] == ["project_id", "series_id", "version"]
        assert unique == {"uq_runs_experiment_plan", "uq_run_metrics_slice"}
        assert checks == {
            "ck_plan_revision",
            "ck_plan_status_version",
            "ck_snapshot_seed",
            "ck_experiment_status",
            "ck_experiment_retest",
            "ck_experiment_parent",
            "ck_run_status",
            "ck_metric_sample_count",
            "ck_metric_missing_reason",
            "ck_finding_kind",
            "ck_reports_runs_pg",
        }
        seed_run(db)
        db.add_all([metric(Decimal("123456789012.345678")), report(["run"])])
    with pg() as db:
        assert db.get(PlanVersion, "p7").config == scenario().plan.config.model_dump(mode="json")
        assert db.get(InputSnapshot, "snap").conditions == scenario().snapshot.model_dump(
            mode="json"
        )
        assert db.get(RunMetric, "m").value == Decimal("123456789012.345678")
        assert db.get(Report, "report").run_ids == ["run"]


def test_postgres_checks_and_sql_null(pg):
    with pg.begin() as db:
        seed_run(db)
        assert db.scalar(select(Experiment.single_change.is_(None)))
        with rejected(db, "23514", "ck_reports_runs_pg"):
            db.add(report([]))
        for field in [{"parent_experiment_id": "exp"}, {"single_change": {"path": "x"}}]:
            with rejected(db, "23514", "ck_experiment_retest"):
                db.add(
                    Experiment(
                        project_id=PROJECT, model_version_id=MODEL, snapshot_id="snap", **field
                    )
                )
        for value, reason in [(None, None), (None, "  "), (1, "缺少单价")]:
            with rejected(db, "23514", "ck_metric_missing_reason"):
                db.add(metric(value, reason))
        db.add(metric(None, "缺少单价"))


def test_restrict_foreign_keys(pg):
    with pg.begin() as db:
        seed_run(db)
        for table, constraint in [
            (PlanVersion, "runs_plan_version_id_fkey"),
            (InputSnapshot, "experiments_snapshot_id_fkey"),
            (Experiment, "runs_experiment_id_fkey"),
        ]:
            with rejected(db, "23503", constraint):
                db.execute(delete(table))
        # Leave the report as the only reference to the experiment.
        db.add(report(["run"]))
        db.flush()
        db.execute(delete(Run))
        with rejected(db, "23503", "reports_experiment_id_fkey"):
            db.execute(delete(Experiment))


def race(pg, operation):
    """Hold the winner's transaction until PostgreSQL confirms the other backend is waiting."""
    ready = Barrier(2, timeout=10)
    pids = [None, None]
    observed = Event()

    def attempt(index):
        with pg.begin() as db:
            pids[index] = db.scalar(select(func.pg_backend_pid()))
            ready.wait()
            assert pids[0] != pids[1]
            result = operation(db, index)
            if not observed.is_set():
                deadline = monotonic() + 5
                query = text("SELECT pg_backend_pid() = ANY(pg_blocking_pids(:other))")
                while not db.scalar(query, {"other": pids[1 - index]}):
                    if monotonic() >= deadline:
                        pytest.fail("未观察到另一连接等待本事务的锁")
                    sleep(0.01)
                observed.set()
            return result

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(attempt, range(2)))


def test_concurrent_series_freeze(pg):
    with pg.begin() as db:
        db.add_all([draft("p7"), draft("p8")])
        assert db.scalars(select(PlanVersion.version)).all() == [None, None]

    def freeze(db, index):
        service = PlanService(FakeAuthProvider("A"), FakeConfirmedModelReader())
        result = service.freeze_plan(db, ["p7", "p8"][index])
        assert (
            db.scalar(
                text(
                    "SELECT count(*) FROM pg_locks WHERE pid = pg_backend_pid() "
                    "AND locktype = 'advisory' AND granted"
                )
            )
            == 1
        )
        return result.version

    assert sorted(race(pg, freeze)) == [1, 2]
    with pg.begin() as db:
        assert db.scalars(select(PlanVersion.version).order_by(PlanVersion.version)).all() == [1, 2]
        with rejected(db, "23505", "uq_plan_versions_series_frozen_version"):
            db.execute(update(PlanVersion).where(PlanVersion.version == 2).values(version=1))


def test_locked_card_replay_and_rollback(pg):
    cards = Table(
        "assistant_actions_stub",
        MetaData(),
        Column("id", String, primary_key=True),
        Column("status", String, nullable=False),
        Column("receipt", JSONB),
    )
    with pg.begin() as db:
        cards.create(db.connection())
        db.execute(cards.insert().values(id="k1", status="pending"))
        db.add(draft())

    def accept(db, *, fail=False):
        card = db.execute(select(cards).where(cards.c.id == "k1").with_for_update()).one()
        if card.status == "applied":
            return card.receipt
        plans = PlanService(FakeAuthProvider("A"), FakeConfirmedModelReader())
        result = plans.apply_plan_action(
            db,
            project_id=PROJECT,
            user_id="A",
            plan_id="p7",
            action_type="update_plan_title",
            final_value="华南试点版",
            expected_revision=3,
            action_id=card.id,
        ).model_dump(mode="json")
        assert db.get(PlanVersion, "p7").revision == 4
        db.execute(
            cards.update()
            .where(cards.c.id == card.id)
            .values(status=None if fail else "applied", receipt=result)
        )
        return result

    with pytest.raises(IntegrityError) as error, pg.begin() as db:
        accept(db, fail=True)
    assert error.value.orig.sqlstate == "23502"
    with pg() as db:
        plan = db.get(PlanVersion, "p7")
        assert (plan.title, plan.revision) == ("原值", 3)
        assert db.scalar(select(cards.c.status)) == "pending"
    first, second = race(pg, lambda db, _: accept(db))
    with pg() as db:
        assert (
            first
            == second
            == db.scalar(select(cards.c.receipt))
            == {
                "action_id": "k1",
                "status": "applied",
                "target": {"type": "plan", "id": "p7", "revision": 4},
            }
        )
        plan = db.get(PlanVersion, "p7")
        assert (plan.title, plan.revision) == ("华南试点版", 4)


def prepare_refund(db, plans, service):
    ids = []
    for name in "ABC":
        payload = PlanCreateRequest(
            model_version_id=MODEL, title=name, config=scenario(name).plan.config
        )
        plan = plans.create_plan(db, PROJECT, payload)
        ids.append(plans.freeze_plan(db, plan.id).id)
    snapshot = service.create_snapshot(
        db, PROJECT, SnapshotCreateRequest(model_version_id=MODEL, conditions=scenario().snapshot)
    )
    selection = ExperimentCreateRequest(
        model_version_id=MODEL,
        snapshot_id=snapshot.id,
        plan_version_ids=ids,
        baseline_plan_version_id=ids[0],
    )
    return service.prepare_experiment(db, PROJECT, selection)


def check_metrics(db, service, experiment_id, expected):
    comparison = service.get_comparison(db, experiment_id, ComparisonQuery())
    assert comparison.status == "completed"
    assert [run.plan_title for run in comparison.summary] == list(expected)
    keys = (
        "response_time_minutes",
        "resolution_rate",
        "human_operations",
        "relative_human_load",
        "operating_cost",
    )
    baseline = None
    for run in comparison.summary:
        assert run.status == "completed"
        assert {m.metric_key: m.value for m in run.metrics} == dict(
            zip(keys, expected[run.plan_title], strict=True)
        )
        # Compare every persisted slice (including missing values) against its source events.
        events = list(iter_run_events(PROJECT, db.get(Run, run.run_id)))
        if run.is_baseline:
            baseline = events
        slices = compute_run_metrics(
            events,
            unit_costs=scenario().snapshot.unit_costs,
            baseline_events=baseline,
            is_baseline=run.is_baseline,
        )
        stored = db.scalars(select(RunMetric).where(RunMetric.run_id == run.run_id)).all()
        assert len(stored) == len(slices)
        rows = {(m.metric_key, m.time_bucket, m.business_category): m for m in stored}
        for item in slices:
            row = rows[item.metric_key, item.time_bucket, item.business_category]
            value = (
                None
                if item.value is None
                else Decimal(str(item.value)).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
            )
            assert row.value == value
            assert (row.unit, row.sample_count, row.calculation_basis, row.missing_reason) == (
                item.unit,
                item.sample_count,
                item.calculation_basis,
                item.missing_reason,
            )
    return comparison


def test_worker_refund_retest_and_report(pg, tmp_path):
    auth, reader = FakeAuthProvider("A"), FakeConfirmedModelReader()
    plans, service, reporting = (
        PlanService(auth, reader),
        ExperimentService(auth, reader),
        ReportService(auth),
    )
    with pg.begin() as db:
        jobs = [prepare_refund(db, plans, service) for _ in range(2)]
    # Each job uses a real transaction before either worker can proceed.
    pids = set()
    ready = Barrier(2, timeout=10)

    def on_begin(session, transaction, connection):
        if len(pids) < 2:
            pids.add(connection.scalar(select(func.pg_backend_pid())))
            ready.wait()

    worker = SimulationWorker(
        MockSimulationAdapter(), SqlAlchemyRunStore(pg), tmp_path, max_workers=2
    )
    event.listen(pg, "after_begin", on_begin)
    try:
        futures = [worker.submit_experiment_async(detail.id, requests) for detail, requests in jobs]
        for future in futures:
            assert future.result(timeout=30).status == "completed"
        assert len(pids) == 2
        expected = {
            "A": (104.917040, 1, 80, 1, 640),
            "B": (144.840593, 1, 102, 0.9, 609),
            "C": (9.658884, 1, 102, 0.9, 609),
        }
        with pg.begin() as db:
            parent, replica = (detail for detail, _ in jobs)
            comparison = check_metrics(db, service, parent.id, expected)
            check_metrics(db, service, replica.id, expected)
            waits = {
                item.plan_title: s.avg_wait_minutes
                for item in comparison.stage_distribution
                for s in item.stages
                if s.stage == "review"
            }
            assert waits == pytest.approx({"B": 136.40078444, "C": 1.21907495})
            run = parent.runs[1]
            query = RunEventsQuery(stage="review", event_type="review_completed", page_size=100)
            page = service.list_run_events(db, run.id, query)
            assert page.total == len(page.items) == 80
            evidence = max(page.items, key=lambda item: item.wait_minutes)
            finding = reporting.create_finding(
                db,
                parent.id,
                FindingCreateRequest(
                    run_id=run.id,
                    evidence_ref={"event_id": evidence.event_id, "stage": "review"},
                    content="B 的复核队列存在等待",
                ),
            )
            change = RetestCreateRequest(
                base_plan_version_id=run.plan_version_id,
                plan_title="B 扩容",
                single_change={"path": "role_capacities.finance", "old_value": 1, "new_value": 4},
            )
            child, requests = service.prepare_retest(db, parent.id, change)
        assert (
            worker.submit_experiment_async(child.id, requests).result(timeout=30).status
            == "completed"
        )
    finally:
        worker.shutdown(wait=True)
        event.remove(pg, "after_begin", on_begin)

    with pg.begin() as db:
        saved = service.get_experiment(db, child.id)
        assert (saved.parent_experiment_id, saved.snapshot_id) == (parent.id, parent.snapshot_id)
        assert saved.single_change == change.single_change.model_dump()
        assert saved.runs[1].plan_version == 2
        check_metrics(db, service, child.id, {"A": expected["A"], "B 扩容": expected["C"]})
        frozen = reporting.create_report(
            db,
            parent.id,
            ReportCreateRequest(
                title="退款复盘", run_ids=[r.id for r in parent.runs], finding_ids=[finding.id]
            ),
        )
        assert evidence.event_id in frozen.body and finding.content in frozen.body
        assert all(str(row[0]) in frozen.body for row in expected.values())
    with pg.begin() as db:
        db.execute(update(Finding).where(Finding.id == finding.id).values(content="后续补充"))
    with pg() as db:
        assert reporting.get_report(db, frozen.id) == frozen


def test_reports_http_contract_and_ownership(pg):
    from fastapi.testclient import TestClient

    with pg.begin() as db:
        seed_run(db)
        db.add(report(["run"]))

    def get_db():
        with pg() as db:
            yield db

    auth = FakeAuthProvider("A")
    service = ReportService(auth)
    app = FastAPI()
    reports.register_contract_error_handlers(app)
    app.include_router(reports.router)
    app.dependency_overrides[reports.get_db] = get_db
    app.dependency_overrides[reports.get_report_service] = lambda: service
    listing, detail = "/api/v1/me/reports", "/api/v1/reports/report"
    with TestClient(app) as client:
        page, result = client.get(listing), client.get(detail)
        assert page.status_code == result.status_code == 200
        data = ReportDetail.model_validate(result.json())
        assert (data.id, data.project_id, data.experiment_id, data.title) == (
            "report",
            PROJECT,
            "exp",
            "退款复盘",
        )
        assert data.body == "# 退款复盘" and data.run_ids == ["run"]
        assert page.json() == {
            "items": [data.model_dump(mode="json", exclude={"body", "run_ids"})],
            "total": 1,
            "page": 1,
            "page_size": 20,
        }
        with pg() as db:
            bound = service.bind(db)
            assert bound.get_report("A", data.id) == data
            assert bound.list_my_reports("A", PageParams()) == ReportPage.model_validate(
                page.json()
            )
        auth.switch_user("B")
        assert client.get(listing).json() == {"items": [], "total": 0, "page": 1, "page_size": 20}
        denied, missing = client.get(detail), client.get("/api/v1/reports/missing")
        assert denied.status_code == missing.status_code == 404
        assert (
            denied.json()
            == missing.json()
            == {"code": "not_found", "message": "资源不存在", "detail": None}
        )
        auth.switch_user(None)
        assert client.get(listing).status_code == client.get(detail).status_code == 401
