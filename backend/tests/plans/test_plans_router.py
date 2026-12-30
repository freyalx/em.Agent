from datetime import datetime

import pytest
from app.modules.plans.router import (
    get_db,
    get_plan_service,
    register_contract_error_handlers,
    router,
)
from app.modules.zpj_contracts import ValidationError
from fastapi import FastAPI
from fastapi.testclient import TestClient

BASE = "/api/v1"
LIST = f"{BASE}/projects/project-a/plans"


@pytest.fixture
def client(service, sessions):
    def request_session():
        with sessions() as db:
            yield db

    app = FastAPI()
    register_contract_error_handlers(app)
    app.dependency_overrides[get_db] = request_session
    app.dependency_overrides[get_plan_service] = lambda: service
    app.include_router(router)
    with TestClient(app) as http:
        yield http


def error(response, status, code):
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"code", "message", "detail"}
    assert body["code"] == code and body["message"]
    if status in (401, 404):
        assert body["detail"] is None and "current_revision" not in response.text
    return body["detail"]


@pytest.fixture
def created(client, draft_data):
    response = client.post(LIST, json=draft_data)
    assert response.status_code == 201, response.text
    return response.json()


def test_complete_http_cycle(client, created):
    assert (created["revision"], created["status"], created["version"]) == (1, "draft", None)
    assert datetime.fromisoformat(created["created_at"]).tzinfo
    path = f"{BASE}/plans/{created['id']}"
    response = client.patch(path, json={"expected_revision": 1, "title": "试点版"})
    assert response.status_code == 200
    updated = response.json()
    assert updated["revision"] == 2 and updated["title"] == "试点版"
    assert updated["saved_at"] > created["saved_at"]
    response = client.post(f"{path}/freeze", json={"expected_revision": 2, "change_note": "首版"})
    assert response.status_code == 200
    frozen = response.json()
    assert (frozen["status"], frozen["version"], frozen["revision"]) == ("frozen", 1, 3)
    assert frozen["change_note"] == "首版" and frozen["config"] == created["config"]
    assert client.get(path).json() == frozen
    summary = {k: v for k, v in frozen.items() if k != "config"}
    response = client.get(LIST, params={"status": "frozen", "page_size": 1})
    assert response.json() == {"items": [summary], "total": 1, "page": 1, "page_size": 1}
    assert client.get(LIST, params={"status": "draft"}).json()["total"] == 0
    export = client.get(f"{path}/export")
    assert export.status_code == 200 and export.headers["content-type"] == "application/json"
    assert (
        export.headers["content-disposition"] == f'attachment; filename="plan-{created["id"]}.json"'
    )
    assert export.json()["plan"] == frozen and export.json()["schema_version"] == "1.0"
    assert datetime.fromisoformat(export.json()["exported_at"]).tzinfo


@pytest.mark.parametrize(
    ("user", "status", "code"),
    [
        (None, 401, "unauthorized"),
        ("B", 404, "not_found"),
    ],
)
def test_isolation_all_routes(client, auth, created, draft_data, user, status, code):
    path = f"{BASE}/plans/{created['id']}"
    auth.switch_user(user)
    for method, url, data in [
        ("GET", LIST, None),
        ("POST", LIST, draft_data),
        ("GET", path, None),
        ("PATCH", path, {"expected_revision": 99, "title": "越权"}),
        ("POST", f"{path}/freeze", {"expected_revision": 99}),
        ("GET", f"{path}/export", None),
        ("PATCH", path, {}),
        ("GET", LIST + "?page=0", None),
    ]:
        error(client.request(method, url, json=data), status, code)
    auth.switch_user("A")
    assert client.get(path).json() == created


def test_cross_project_clone_and_unknown_id(client, auth, created):
    auth.switch_user("B")
    response = client.post(
        f"{BASE}/projects/project-b/plans",
        json={
            "previous_version_id": created["id"],
            "series_id": "wrong",
        },
    )
    error(response, 404, "not_found")
    missing = client.get(f"{BASE}/plans/missing")
    error(missing, 404, "not_found")
    assert missing.json() == response.json()


def test_http_conflicts_and_empty_freeze_body(client, created):
    path = f"{BASE}/plans/{created['id']}"
    for response in [
        client.patch(path, json={"expected_revision": 0, "title": "旧值"}),
        client.post(f"{path}/freeze", json={"expected_revision": 0}),
    ]:
        assert error(response, 409, "revision_conflict") == {"current_revision": 1}
    assert client.get(path).json() == created
    assert client.post(f"{path}/freeze").json()["version"] == 1
    error(client.post(f"{path}/freeze"), 409, "plan_frozen")
    error(client.patch(path, json={"expected_revision": 1, "title": "新值"}), 409, "plan_frozen")
    error(
        client.post(LIST, json={"model_version_id": "refund-draft", "title": "草稿"}),
        409,
        "model_unconfirmed",
    )


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"model_version_id": "refund-v1", "title": "  "},
        {"title": "缺模型"},
        {"title": "未知字段", "model_version_id": "refund-v1", "revision": 2},
    ],
)
def test_create_validation(client, body):
    error(client.post(LIST, json=body), 422, "validation_error")
    assert client.get(LIST).json()["total"] == 0


@pytest.mark.parametrize(
    "body",
    [
        {"title": "缺修订号"},
        {"expected_revision": 1},
        {"expected_revision": 1, "title": "  "},
        {"expected_revision": 1, "config": {"role_capacities": {"finance": -1}}},
        {
            "expected_revision": 1,
            "config": {
                "task_allocations": [
                    {"task_type": "退款", "handler_type": "ai", "ai_share": 1.1},
                ]
            },
        },
        {"expected_revision": 1, "config": {"unexpected": True}},
    ],
)
def test_patch_validation(client, created, body):
    path = f"{BASE}/plans/{created['id']}"
    assert error(client.patch(path, json=body), 422, "validation_error")["issues"]
    assert client.get(path).json() == created


def test_business_validation_and_query_limits(client):
    draft = client.post(LIST, json={"title": "未分配", "model_version_id": "refund-v1"}).json()
    path = f"{BASE}/plans/{draft['id']}"
    detail = error(client.post(f"{path}/freeze"), 422, "plan_validation_failed")
    assert detail["issues"] and client.get(path).json() == draft
    for query in ("page_size=101", "status=bad", "user_id=B"):
        error(client.get(f"{LIST}?{query}"), 422, "validation_error")


def test_router_rolls_back_failed_request(client, service, monkeypatch, created):
    original = service.update_plan

    def fail_after_flush(db, plan_id, payload):
        original(db, plan_id, payload)
        raise ValidationError(message="模拟写入后失败")

    monkeypatch.setattr(service, "update_plan", fail_after_flush)
    path = f"{BASE}/plans/{created['id']}"
    error(
        client.patch(path, json={"expected_revision": 1, "title": "失败"}), 422, "validation_error"
    )
    assert client.get(path).json() == created
