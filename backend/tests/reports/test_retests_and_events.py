from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest
from app.modules.experiments.models import Experiment, Run
from app.modules.experiments.service import dispatch_experiment
from app.modules.plans.models import PlanVersion
from app.modules.zpj_contracts import (
    ConflictError,
    NotFoundError,
    RetestActionResult,
    RetestActions,
    ValidationError,
)
from sqlalchemy import JSON, Column, MetaData, String, Table, func, select

from .conftest import BASE, PROJECT, created, frozen_plan


def retest_path(parent):
    return f"{BASE}/experiments/{parent['id']}/retests"


def test_event_pagination_filters_and_scope(client, parent, auth):
    path = f"{BASE}/runs/{parent['runs'][1]['id']}/events"
    page = client.get(path, params={"stage": "review", "page_size": 6}).json()
    assert page["total"] == 160 and len(page["items"]) == 6
    next_page = client.get(path + "?stage=review&page=2&page_size=6").json()
    seqs = [e["seq"] for e in page["items"] + next_page["items"]]
    assert seqs == sorted(set(seqs))
    event = next(e for e in page["items"] if e["event_type"] == "review_queued")
    query = {
        k: event[k]
        for k in (
            "task_id",
            "event_type",
            "time_bucket",
            "business_category",
            "actor_role_id",
            "stage",
        )
    }
    assert client.get(path, params=query).json()["items"] == [event]
    assert client.get(path, params=query | {"outcome": "failed"}).json()["total"] == 0
    assert client.get(path + "?outcome=resolved").json()["total"] == 80
    assert client.get(path + "?event_type=invalid").status_code == 422
    assert client.get(BASE + "/runs/unknown/events").status_code == 404
    auth.switch_user("B")
    assert client.get(path + "?page=0").status_code == 404


@pytest.mark.parametrize("mode", ["missing", "symlink", "corrupt", "unfinished"])
def test_invalid_replay_returns_empty_page(client, parent, db, tmp_path, mode):
    run = db.get(Run, parent["runs"][1]["id"])
    path = Path(run.replay_path)
    if mode == "missing":
        path.unlink()
    elif mode == "symlink":
        path.rename(tmp_path / "elsewhere")
        path.symlink_to(tmp_path / "elsewhere")
    elif mode == "corrupt":
        with path.open("a") as stream:
            stream.write("invalid")
    else:
        run.status = "running"
        db.commit()
    response = client.get(f"{BASE}/runs/{run.id}/events?page=2&page_size=9")
    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0, "page": 2, "page_size": 9}


def test_auto_retest_is_single_change_and_improves_wait(client, parent, change, jobs):
    child = created(client.post(retest_path(parent), json=change))
    assert child["parent_experiment_id"] == parent["id"]
    assert child["single_change"] == change["single_change"]
    assert (
        child["snapshot"] == parent["snapshot"]
        and child["model_version_id"] == parent["model_version_id"]
    )
    assert child["baseline_plan_version_id"] == parent["baseline_plan_version_id"]
    assert child["total_runs"] == 2 and child["status"] == "queued"
    base = client.get(f"{BASE}/plans/{change['base_plan_version_id']}").json()
    derived = client.get(f"{BASE}/plans/{child['runs'][1]['plan_version_id']}").json()
    assert (
        derived["previous_version_id"] == base["id"] and derived["series_id"] == base["series_id"]
    )
    assert derived["version"] == base["version"] + 1 and derived["status"] == "frozen"
    assert derived["config"] == base["config"] | {"role_capacities": {"finance": 4}}
    assert derived["title"] == "B 扩容" and derived["change_note"] == change["change_note"]
    assert jobs[child["id"]].result(timeout=10).status == "completed"

    def wait(exp):
        comparison = client.get(f"{BASE}/experiments/{exp['id']}/comparison").json()
        return next(
            s["avg_wait_minutes"]
            for s in comparison["stage_distribution"][1]["stages"]
            if s["stage"] == "review"
        )

    assert wait(child) == pytest.approx(1.21907495)
    assert wait(parent) == pytest.approx(136.40078444)


@pytest.mark.parametrize(
    ("path", "old", "new"),
    [
        ("task_allocations.0.ai_share", 0.8, 0.6),
        ("review_rules.0.required", True, False),
        ("review_rules.0.trigger", "all", "ai_handled"),
        ("task_allocations.0.ai_unit_cost", None, 0),
    ],
)
def test_other_controlled_fields(client, parent, change, path, old, new, jobs):
    change["single_change"] = {"path": path, "old_value": old, "new_value": new}
    child = created(client.post(retest_path(parent), json=change | {"keep_baseline": False}))
    assert child["total_runs"] == 1 and child["baseline_plan_version_id"] is None
    assert jobs[child["id"]].result(timeout=10).status == "completed"


@pytest.mark.parametrize("mode", ["single", "multiple", "unchanged", "other_value", "hidden_note"])
def test_existing_candidate(client, parent, change, jobs, mode):
    base_id = change["base_plan_version_id"]
    config = client.get(f"{BASE}/plans/{base_id}").json()["config"]
    if mode != "unchanged":
        config["role_capacities"]["finance"] = 3 if mode == "other_value" else 4
    if mode == "multiple":
        config["task_allocations"][0]["ai_share"] = 0.5
    if mode == "hidden_note":
        config["notes"]["other"] = True
    candidate = frozen_plan(client, {"previous_version_id": base_id, "config": config})
    change.pop("plan_title")
    response = client.post(
        retest_path(parent), json=change | {"candidate_plan_version_id": candidate["id"]}
    )
    if mode == "single":
        child = created(response)
        assert child["runs"][1]["plan_version_id"] == candidate["id"]
        assert jobs[child["id"]].result(timeout=10).status == "completed"
    else:
        assert (
            response.status_code == 422
            and response.json()["code"] == "retest_single_change_violation"
        )
        assert len(jobs) == 1


@pytest.mark.parametrize(
    ("path", "old", "new", "status"),
    [
        ("role_capacities.finance", 2, 4, 409),
        ("role_capacities.finance", 1, 1, 422),
        ("role_capacities.finance", 1, 0, 422),
        ("role_capacities.finance", 1, -1, 422),
        ("role_capacities.finance", True, 4, 409),
        ("role_capacities", {}, {"finance": 4}, 422),
        ("notes.secret", None, "no", 422),
        ("task_allocations.-1.ai_share", 0.8, 0.4, 422),
        ("review_rules.999.trigger", "all", "other", 422),
        ("review_rules.0.name", "退款复核", "其他", 422),
        ("task_allocations.0.ai_share", 0.8, 1.5, 422),
    ],
)
def test_reject_invalid_changes(client, parent, change, path, old, new, status, jobs, db):
    change["single_change"] = {"path": path, "old_value": old, "new_value": new}
    response = client.post(retest_path(parent), json=change)
    assert response.status_code == status, response.text
    if new == 0:
        assert response.json()["code"] == "plan_validation_failed"
    assert len(jobs) == 1 and db.scalar(select(func.count()).select_from(PlanVersion)) == 2


def test_wrong_base_candidate_and_model(client, parent, change, reader):
    path = retest_path(parent)
    base = change["base_plan_version_id"]
    new = frozen_plan(client, {"previous_version_id": base})
    assert client.post(path, json=change | {"base_plan_version_id": new["id"]}).status_code == 409
    change.pop("plan_title")
    assert client.post(path, json=change | {"candidate_plan_version_id": base}).status_code == 422
    assert (
        client.post(path, json=change | {"candidate_plan_version_id": "missing"}).status_code == 404
    )
    draft = created(client.post(PROJECT + "/plans", json={"previous_version_id": base}))
    assert (
        client.post(path, json=change | {"candidate_plan_version_id": draft["id"]}).status_code
        == 409
    )
    reader._models["project-a", "refund-v1"]["status"] = "draft"
    response = client.post(path, json=change)
    assert response.status_code == 409 and response.json()["code"] == "model_unconfirmed"


def action(service: RetestActions, db, parent, change, user="A"):
    return service.apply_retest_action(
        db,
        project_id="project-a",
        user_id=user,
        experiment_id=parent["id"],
        final_value=change,
        action_id="k2",
    )


def test_action_rollback_and_authorization(service, db, parent, change, sessions, jobs):
    with pytest.raises(NotFoundError):
        action(service, db, parent, change, user="B")
    with pytest.raises(ValidationError):
        action(service, db, parent, {})
    result = action(service, db, parent, change)
    assert result.model_dump() == {
        "action_id": "k2",
        "status": "applied",
        "target": {"type": "experiment", "id": result.target.id},
    }
    assert db.get(Experiment, result.target.id).status == "queued" and len(jobs) == 1
    db.rollback()
    with sessions() as fresh:
        assert fresh.get(Experiment, result.target.id) is None
        assert [
            fresh.scalar(select(func.count()).select_from(t))
            for t in (PlanVersion, Experiment, Run)
        ] == [2, 1, 2]


def test_concurrent_card_receipt_and_post_commit_dispatch(
    service, sessions, parent, change, jobs, worker
):
    cards = Table(
        "assistant_actions_stub",
        MetaData(),
        Column("id", String, primary_key=True),
        Column("receipt", JSON),
    )
    with sessions.begin() as db:
        cards.create(db.connection())
        db.execute(cards.insert().values(id="k2"))
    gate = Barrier(2)

    def click():
        with sessions.begin() as db:
            gate.wait(timeout=5)
            # SQLite equivalent of locking the card before checking its receipt.
            db.connection().exec_driver_sql("BEGIN IMMEDIATE")
            saved = db.scalar(select(cards.c.receipt).where(cards.c.id == "k2"))
            if saved:
                return RetestActionResult.model_validate(saved)
            result = action(service, db, parent, change)
            db.execute(cards.update().where(cards.c.id == "k2").values(receipt=result.model_dump()))
            return result

    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(click) for _ in range(2)]
        first, second = [f.result(timeout=10) for f in futures]
    assert first == second and len(jobs) == 1
    key = first.target.id
    with sessions() as db:
        assert [
            db.scalar(select(func.count()).select_from(t)) for t in (PlanVersion, Experiment, Run)
        ] == [3, 2, 4]
        requests = service.build_run_requests(db, key)
        assert len(requests) == 2 and all(r.snapshot.seed == 42 for r in requests)
        db.commit()
        dispatch_experiment(db, worker, key, requests)
    assert jobs[key].result(timeout=10).status == "completed"
    with sessions() as db:
        with pytest.raises(ConflictError):
            service.build_run_requests(db, key)
        assert db.get(Experiment, key).status == "completed"


def test_retest_rejected_by_closed_pool(client, worker, parent, change):
    worker.shutdown()
    response = client.post(retest_path(parent), json=change)
    assert response.status_code == 503
    child = client.get(f"{BASE}/experiments/{response.json()['detail']['experiment_id']}").json()
    assert child["status"] == "failed" and child["failed_runs"] == 2


def test_candidate_from_another_project_or_model(client, parent, change, auth, plan_payloads):
    change.pop("plan_title")
    payload = plan_payloads[2].model_dump(mode="json")
    wrong_model = frozen_plan(client, payload | {"model_version_id": "refund-v2"})
    auth.switch_user("B")
    foreign = created(
        client.post(
            BASE + "/projects/project-b/plans", json=payload | {"model_version_id": "refund-b"}
        )
    )
    assert client.post(f"{BASE}/plans/{foreign['id']}/freeze").status_code == 200
    auth.switch_user("A")
    for plan, status in [(wrong_model, 409), (foreign, 404)]:
        response = client.post(
            retest_path(parent), json=change | {"candidate_plan_version_id": plan["id"]}
        )
        assert response.status_code == status


def test_retest_concurrent_derivation_allocates_two_versions(service, sessions, parent, change):
    from app.modules.experiments.schemas import RetestCreateRequest

    gate = Barrier(2)

    def create():
        with sessions.begin() as db:
            gate.wait(timeout=5)
            detail, _ = service.prepare_retest(
                db, parent["id"], RetestCreateRequest.model_validate(change)
            )
            return detail.runs[1].plan_version

    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(create) for _ in range(2)]
        assert sorted(f.result(timeout=10) for f in futures) == [2, 3]


def test_baseline_retest_keeps_original_as_control(client, parent, change, jobs):
    change["base_plan_version_id"] = parent["baseline_plan_version_id"]
    child = created(client.post(retest_path(parent), json=change))
    assert child["baseline_plan_version_id"] == parent["baseline_plan_version_id"]
    assert child["total_runs"] == 2
    assert jobs[child["id"]].result(timeout=10).status == "completed"
