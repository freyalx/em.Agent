import pytest
from app.modules.experiments.models import Experiment, Run
from app.modules.experiments.schemas import (
    ExperimentCreateRequest,
    SnapshotCreateRequest,
)
from app.modules.plans.schemas import PlanCreateRequest
from sqlalchemy import event, select

BASE = "/api/v1"
PROJECT = f"{BASE}/projects/project-a"
LIST = f"{PROJECT}/experiments"
SNAPSHOTS = f"{PROJECT}/snapshots"
MINE = f"{BASE}/experiments"


def error(response, status, code):
    assert response.status_code == status, response.text
    result = response.json()
    assert set(result) == {"code", "message", "detail"}
    assert result["code"] == code and result["message"]
    if status in (401, 404):
        assert result["detail"] is None
    return result


def queue_b(auth, plan_service, service, db, conditions):
    auth.switch_user("B")
    draft = plan_service.create_plan(
        db,
        "project-b",
        PlanCreateRequest(
            title="B 的方案",
            model_version_id="refund-b",
            config={
                "task_allocations": [
                    {"task_type": "退款", "handler_type": "human", "role_id": "support"}
                ]
            },
        ),
    )
    plan = plan_service.freeze_plan(db, draft.id)
    snap = service.create_snapshot(
        db, "project-b", SnapshotCreateRequest(model_version_id="refund-b", conditions=conditions)
    )
    detail, _ = service.prepare_experiment(
        db,
        "project-b",
        ExperimentCreateRequest(
            model_version_id="refund-b", snapshot_id=snap.id, plan_version_ids=[plan.id]
        ),
    )
    db.commit()
    auth.switch_user("A")
    return detail.id


def test_http_cycle_with_real_thread_and_two_owners(
    client,
    adapter,
    worker,
    auth,
    service,
    plan_service,
    db,
    conditions,
    plan_payloads,
):
    other = queue_b(auth, plan_service, service, db, conditions)
    ids = []
    for payload in plan_payloads:
        response = client.post(f"{PROJECT}/plans", json=payload.model_dump(mode="json"))
        assert response.status_code == 201
        plan_id = response.json()["id"]
        frozen = client.post(f"{BASE}/plans/{plan_id}/freeze", json={"expected_revision": 1})
        assert frozen.status_code == 200 and frozen.json()["status"] == "frozen"
        ids.append(plan_id)
    snap = client.post(
        SNAPSHOTS,
        json={
            "model_version_id": "refund-v1",
            "name": "售后快照",
            "conditions": conditions.model_dump(mode="json"),
        },
    )
    assert snap.status_code == 201 and snap.json()["conditions"] == conditions.model_dump(
        mode="json"
    )
    payload = {
        "model_version_id": "refund-v1",
        "snapshot_id": snap.json()["id"],
        "plan_version_ids": ids,
        "baseline_plan_version_id": ids[0],
        "title": "售后对比",
    }
    adapter.release.clear()
    try:
        response = client.post(LIST, json=payload)
        assert response.status_code == 201, response.text
        initial = response.json()
        assert initial["status"] == "queued" and initial["total_runs"] == 3
        assert all(r["status"] == "queued" and r["started_at"] is None for r in initial["runs"])
        path = f"{MINE}/{initial['id']}"
        assert adapter.entered.wait(timeout=3)
        # The gate is reached only after independent worker transactions see committed rows.
        page = client.get(MINE, params={"status": "running"}).json()
        assert page["total"] == 1 and page["items"][0]["id"] == initial["id"]
        progress = client.get(path).json()
        assert progress["status"] == "running" and progress["runs"][0]["status"] == "running"
        assert progress["runs"][0]["started_at"] and progress["runs"][0]["engine_run_id"]
        assert progress["runs"][1]["status"] == "queued"
        assert client.get(LIST, params={"status": "running"}).json()["total"] == 1
        pending = client.get(path + "/comparison").json()
        assert all(not row["metrics"] for row in pending["summary"])
        assert all(row["note"] for row in pending["stage_distribution"])
        auth.switch_user("B")
        mine = client.get(MINE, params={"status": "running"}).json()
        assert mine["total"] == 1 and mine["items"][0]["id"] == other
        error(client.get(path), 404, "not_found")
        error(client.get(path + "/comparison"), 404, "not_found")
    finally:
        auth.switch_user("A")
        adapter.release.set()
        worker.shutdown(wait=True)

    final = client.get(path).json()
    assert final["status"] == "completed" and final["finished_at"] and final["completed_runs"] == 3
    assert final["snapshot"] == snap.json()
    assert all(r["finished_at"] and not r["failure_reason"] for r in final["runs"])
    assert all("run_dir" not in r and "replay_path" not in r for r in final["runs"])
    assert client.get(MINE, params={"status": "running"}).json()["total"] == 0
    assert (
        client.get(LIST, params={"status": "completed", "model_version_id": "refund-v1"}).json()[
            "total"
        ]
        == 1
    )
    comparison = client.get(path + "/comparison").json()
    assert comparison["status"] == "completed" and comparison["baseline_plan_version_id"] == ids[0]
    assert len(comparison["summary"]) == 3 and all(
        len(r["metrics"]) == 5 for r in comparison["summary"]
    )
    waits = {
        r["plan_title"]: stage["avg_wait_minutes"]
        for r in comparison["stage_distribution"]
        for stage in r["stages"]
        if stage["stage"] == "review"
    }
    assert waits["B"] > 100 * waits["C"]
    filtered = client.get(
        path + "/comparison", params={"time_bucket": "H00", "business_category": "售后"}
    ).json()
    assert filtered["summary"] == comparison["summary"]
    for series in filtered["trends"]:
        assert series["metrics"] and all(
            m["time_bucket"] != "ALL" and m["business_category"] == "售后"
            for m in series["metrics"]
        )
    for series in filtered["category_breakdown"]:
        assert len(series["metrics"]) == 5 and all(
            m["time_bucket"] == "H00" for m in series["metrics"]
        )
    assert sum(s["human_ops"] for s in filtered["stage_distribution"][0]["stages"]) < 80
    empty = client.get(path + "/comparison", params={"business_category": "other"}).json()
    assert not empty["trends"][0]["metrics"] and empty["stage_distribution"][0]["note"]


@pytest.mark.parametrize(
    ("user", "status", "code"), [(None, 401, "unauthorized"), ("B", 404, "not_found")]
)
def test_auth_precedes_validation(client, selection, db, auth, service, user, status, code):
    detail, _ = service.prepare_experiment(db, "project-a", selection)
    db.commit()
    path = f"{MINE}/{detail.id}"
    auth.switch_user(user)
    for response in [
        client.post(SNAPSHOTS, json={}),
        client.get(LIST + "?status=bad"),
        client.post(LIST, json={}),
        client.get(path),
        client.get(path + "/comparison?unexpected=1"),
    ]:
        error(response, status, code)
    if user is None:
        error(client.get(MINE + "?page=0"), 401, "unauthorized")
    else:
        assert client.get(MINE + "?status=running").json()["total"] == 0
        error(client.get(f"{MINE}/missing"), 404, "not_found")
        error(
            client.post(
                f"{BASE}/projects/project-b/experiments",
                json={
                    **selection.model_dump(),
                    "model_version_id": "refund-b",
                },
            ),
            404,
            "not_found",
        )


@pytest.mark.parametrize(
    "override",
    [
        {"plan_version_ids": []},
        {"plan_version_ids": ["p", "p"], "baseline_plan_version_id": None},
        {"baseline_plan_version_id": "other"},
        {"status": "completed"},
    ],
)
def test_reject_selection(client, selection, adapter, override):
    error(client.post(LIST, json=selection.model_dump() | override), 422, "validation_error")
    assert not adapter.entered.is_set() and client.get(LIST).json()["total"] == 0


def test_http_conflicts_and_missing_objects(client, selection, conditions):
    error(
        client.post(
            SNAPSHOTS,
            json={"model_version_id": "refund-draft", "conditions": conditions.model_dump()},
        ),
        409,
        "model_unconfirmed",
    )
    draft = client.post(
        f"{PROJECT}/plans", json={"model_version_id": "refund-v1", "title": "草稿"}
    ).json()
    body = selection.model_dump()
    error(
        client.post(
            LIST, json=body | {"plan_version_ids": [draft["id"]], "baseline_plan_version_id": None}
        ),
        409,
        "plan_version_mismatch",
    )
    error(
        client.post(LIST, json=body | {"model_version_id": "refund-v2"}),
        409,
        "plan_version_mismatch",
    )
    error(client.post(LIST, json=body | {"snapshot_id": "unknown"}), 404, "not_found")
    error(
        client.post(LIST, json=body | {"plan_version_ids": [*body["plan_version_ids"], "unknown"]}),
        404,
        "not_found",
    )
    error(client.get(MINE + "?user_id=B"), 422, "validation_error")
    error(client.get(LIST + "?page_size=101"), 422, "validation_error")


def test_commit_failure_never_dispatches(client, selection, sessions, adapter):
    def reject_commit(session):
        raise RuntimeError("commit blocked")

    event.listen(sessions, "before_commit", reject_commit)
    try:
        with pytest.raises(RuntimeError, match="commit blocked"):
            client.post(LIST, json=selection.model_dump())
    finally:
        event.remove(sessions, "before_commit", reject_commit)
    assert not adapter.entered.is_set()
    with sessions() as fresh:
        assert fresh.scalar(select(Experiment)) is None and fresh.scalar(select(Run)) is None


def test_closed_worker_does_not_leave_queued_rows(client, worker, selection):
    worker.shutdown()
    failure = error(client.post(LIST, json=selection.model_dump()), 503, "dispatch_failed")
    detail = client.get(f"{MINE}/{failure['detail']['experiment_id']}").json()
    assert detail["status"] == "failed" and detail["failed_runs"] == 3
    assert all(run["failure_reason"] for run in detail["runs"])


def test_partial_failure_visible_over_http(client, selection, adapter, worker):
    adapter.fail_plan_ids = {selection.plan_version_ids[1]}
    response = client.post(LIST, json=selection.model_dump())
    assert response.status_code == 201
    path = f"{MINE}/{response.json()['id']}"
    worker.shutdown(wait=True)
    detail = client.get(path).json()
    assert detail["status"] == "partial_failed" and detail["failed_runs"] == 1
    result = client.get(path + "/comparison").json()
    assert result["summary"][1]["status"] == "failed"
    assert "故障注入" in result["summary"][1]["failure_reason"]
    assert result["stage_distribution"][1]["note"] and not result["stage_distribution"][1]["stages"]
    for index in (0, 2):
        assert len(result["summary"][index]["metrics"]) == 5
        assert result["stage_distribution"][index]["stages"]
    assert client.get(MINE + "?status=partial_failed").json()["total"] == 1
    assert client.get(MINE + "?status=completed").json()["total"] == 0
