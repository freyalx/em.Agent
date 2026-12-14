"""Use the phase 3 file-backed database and the same three request-scoped services."""

import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.modules.experiments import router as experiments
from app.modules.plans import router as plans
from app.modules.reports import router as reports
from app.modules.reports.service import ReportService
from experiments.conftest import (
    adapter,
    auth,
    conditions,
    db,
    plan_payloads,
    plan_service,
    reader,
    service,
    sessions,
    store,
    worker,
)

del sys.path[:2]

__all__ = [
    "adapter",
    "auth",
    "conditions",
    "db",
    "plan_payloads",
    "plan_service",
    "reader",
    "service",
    "sessions",
    "store",
    "worker",
]

BASE = "/api/v1"
PROJECT = BASE + "/projects/project-a"


@pytest.fixture
def report_service(auth):
    return ReportService(auth)


@pytest.fixture
def jobs(worker, monkeypatch):
    futures = {}
    submit = worker.submit_experiment_async

    def track(experiment_id, requests):
        future = submit(experiment_id, requests)
        futures[experiment_id] = future
        return future

    monkeypatch.setattr(worker, "submit_experiment_async", track)
    return futures


@pytest.fixture
def client(sessions, worker, jobs, service, report_service, plan_service):
    def request_db():
        with sessions() as session:
            yield session

    app = FastAPI()
    reports.register_contract_error_handlers(app)
    for module in (plans, experiments, reports):
        app.include_router(module.router)
    app.dependency_overrides[plans.get_db] = request_db
    app.dependency_overrides[plans.get_plan_service] = lambda: plan_service
    app.dependency_overrides[experiments.get_experiment_service] = lambda: service
    app.dependency_overrides[experiments.get_worker] = lambda: worker
    app.dependency_overrides[reports.get_report_service] = lambda: report_service
    with TestClient(app) as http:
        yield http


def created(response):
    assert response.status_code == 201, response.text
    return response.json()


def frozen_plan(client, data):
    draft = created(client.post(PROJECT + "/plans", json=data))
    frozen = client.post(f"{BASE}/plans/{draft['id']}/freeze")
    assert frozen.status_code == 200, frozen.text
    return frozen.json()


@pytest.fixture
def parent(client, jobs, plan_payloads, conditions):
    ids = [frozen_plan(client, p.model_dump(mode="json"))["id"] for p in plan_payloads[:2]]
    snapshot = created(
        client.post(
            PROJECT + "/snapshots",
            json={
                "model_version_id": "refund-v1",
                "conditions": conditions.model_dump(mode="json"),
            },
        )
    )
    initial = created(
        client.post(
            PROJECT + "/experiments",
            json={
                "model_version_id": "refund-v1",
                "snapshot_id": snapshot["id"],
                "plan_version_ids": ids,
                "baseline_plan_version_id": ids[0],
                "title": "售后退款对比",
            },
        )
    )
    assert jobs[initial["id"]].result(timeout=10).status == "completed"
    detail = client.get(f"{BASE}/experiments/{initial['id']}").json()
    assert [r["plan_title"] for r in detail["runs"]] == ["A", "B"]
    return detail


@pytest.fixture
def change(parent):
    return {
        "base_plan_version_id": parent["runs"][1]["plan_version_id"],
        "single_change": {
            "path": "role_capacities.finance",
            "old_value": 1,
            "new_value": 4,
            "reason": "验证复核等待是否由审核容量不足导致",
        },
        "plan_title": "B 扩容",
        "change_note": "仅增加审核容量",
    }
