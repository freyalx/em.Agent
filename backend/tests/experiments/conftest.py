"""File-backed SQLite, separate HTTP and worker sessions, real threaded executor."""

import sys
from pathlib import Path
from threading import Event

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agentsociety import scenario
from app.integrations.agentsociety.mock_adapter import MockSimulationAdapter
from app.modules.experiments import router as experiments
from app.modules.experiments.schemas import (
    ExperimentCreateRequest,
    SnapshotCreateRequest,
)
from app.modules.experiments.service import ExperimentService
from app.modules.experiments.store import SqlAlchemyRunStore
from app.modules.plans import router as plans
from app.modules.plans.models import PlansBase
from app.modules.plans.schemas import PlanCreateRequest
from app.modules.plans.service import PlanService
from app.workers.runner import SimulationWorker
from zpj_stubs import FakeAuthProvider, FakeConfirmedModelReader

del sys.path[:2]


@pytest.fixture
def sessions(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'experiments.db'}",
        connect_args={"check_same_thread": False, "timeout": 10},
    )

    @event.listens_for(engine, "connect")
    def enable_fk(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")

    PlansBase.metadata.create_all(engine)
    try:
        yield sessionmaker(engine)
    finally:
        engine.dispose()


@pytest.fixture
def db(sessions):
    with sessions() as session:
        yield session


@pytest.fixture
def auth():
    return FakeAuthProvider("A")


@pytest.fixture
def reader():
    reader = FakeConfirmedModelReader()
    for project, model in [("project-a", "refund-v2"), ("project-b", "refund-b")]:
        reader._models[project, model] = reader._models["project-a", "refund-v1"] | {
            "project_id": project,
            "id": model,
        }
    return reader


@pytest.fixture
def service(auth, reader):
    return ExperimentService(auth, reader)


@pytest.fixture
def plan_service(auth, reader):
    return PlanService(auth, reader)


@pytest.fixture
def store(sessions):
    return SqlAlchemyRunStore(sessions)


class GateAdapter(MockSimulationAdapter):
    def __init__(self):
        super().__init__()
        self.entered = Event()
        self.release = Event()
        self.release.set()

    def submit(self, request, run_dir):
        self.entered.set()
        if not self.release.wait(timeout=10):
            raise TimeoutError("test gate timeout")
        return super().submit(request, run_dir)


@pytest.fixture
def adapter():
    return GateAdapter()


@pytest.fixture
def worker(adapter, store, tmp_path):
    instance = SimulationWorker(adapter, store, tmp_path / "artifacts")
    try:
        yield instance
    finally:
        adapter.release.set()
        instance.shutdown()


@pytest.fixture
def conditions():
    return scenario().snapshot


@pytest.fixture
def plan_payloads():
    return [
        PlanCreateRequest(title=k, model_version_id="refund-v1", config=scenario(k).plan.config)
        for k in "ABC"
    ]


@pytest.fixture
def selection(db, service, plan_service, conditions, plan_payloads):
    ids = []
    for payload in plan_payloads:
        draft = plan_service.create_plan(db, "project-a", payload)
        ids.append(plan_service.freeze_plan(db, draft.id).id)
    snapshot = service.create_snapshot(
        db,
        "project-a",
        SnapshotCreateRequest(
            model_version_id="refund-v1",
            conditions=conditions,
            name="售后快照",
        ),
    )
    db.commit()
    return ExperimentCreateRequest(
        model_version_id="refund-v1",
        snapshot_id=snapshot.id,
        plan_version_ids=ids,
        baseline_plan_version_id=ids[0],
        title="退款对比",
    )


@pytest.fixture
def client(sessions, worker, service, plan_service):
    def request_db():
        with sessions() as session:
            yield session

    app = FastAPI()
    experiments.register_contract_error_handlers(app)
    app.include_router(plans.router)
    app.include_router(experiments.router)
    app.dependency_overrides[plans.get_db] = request_db
    app.dependency_overrides[plans.get_plan_service] = lambda: plan_service
    app.dependency_overrides[experiments.get_experiment_service] = lambda: service
    app.dependency_overrides[experiments.get_worker] = lambda: worker
    with TestClient(app) as http:
        yield http
