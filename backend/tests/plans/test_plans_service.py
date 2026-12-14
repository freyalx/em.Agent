from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID

import pytest
from app.modules.plans.models import PlanVersion
from app.modules.plans.schemas import (
    PlanCreateRequest,
    PlanFreezeRequest,
    PlanListQuery,
    PlanUpdateRequest,
)
from app.modules.zpj_contracts import (
    ConflictError,
    NotFoundError,
    PlanActionResult,
    PlanActions,
    UnauthorizedError,
    ValidationError,
)
from sqlalchemy import JSON, Column, MetaData, String, Table, select, update
from sqlalchemy.exc import IntegrityError

PROJECT = "project-a"


@pytest.fixture
def draft(service, db, draft_data):
    return service.create_plan(db, PROJECT, PlanCreateRequest(**draft_data))


def action(
    service: PlanActions,
    db,
    plan_id="p7",
    revision=3,
    kind="update_plan_title",
    value="华南试点版",
    user="A",
):
    return service.apply_plan_action(
        db,
        project_id=PROJECT,
        user_id=user,
        plan_id=plan_id,
        action_type=kind,
        final_value=value,
        expected_revision=revision,
        action_id="k1",
    )


def test_history_and_fork(db, service, draft):
    assert UUID(draft.id) and UUID(draft.series_id)
    assert (draft.status, draft.version, draft.revision) == ("draft", None, 1)
    assert draft.created_at.utcoffset().total_seconds() == 0
    first = service.freeze_plan(
        db, draft.id, PlanFreezeRequest(expected_revision=1, change_note="初版")
    )
    assert (first.version, first.revision, first.change_note) == (1, 2, "初版")
    assert first.saved_at > draft.saved_at
    fork = service.create_plan(db, PROJECT, PlanCreateRequest(previous_version_id=first.id))
    assert fork.previous_version_id == first.id
    assert (fork.series_id, fork.model_version_id) == (first.series_id, first.model_version_id)
    assert fork.config == first.config and fork.title == first.title
    assert fork.version is None and fork.revision == 1
    fork.config.notes["region"].append("华北")
    service.update_plan(db, fork.id, PlanUpdateRequest(expected_revision=1, config=fork.config))
    second = service.freeze_plan(db, fork.id)
    assert (second.version, second.revision, second.status) == (2, 3, "frozen")
    assert service.get_plan(db, first.id) == first
    third = service.create_plan(
        db,
        PROJECT,
        PlanCreateRequest(
            previous_version_id=first.id,
            title="覆盖标题",
            config={},
        ),
    )
    assert third.title == "覆盖标题" and not third.config.task_allocations
    query = PlanListQuery(series_id=first.series_id, model_version_id="refund-v1", status="frozen")
    page = service.list_plans(db, PROJECT, query)
    assert page.total == 2 and [p.id for p in page.items] == [second.id, first.id]
    page = service.list_plans(db, PROJECT, PlanListQuery(page=2, page_size=1))
    assert page.total == 3 and page.items[0].id == second.id
    for query in (PlanListQuery(series_id="missing"), PlanListQuery(model_version_id="missing")):
        assert service.list_plans(db, PROJECT, query).total == 0


@pytest.mark.parametrize("data", [{"series_id": "other"}, {"model_version_id": "other"}])
def test_fork_mismatch(service, db, draft, data):
    with pytest.raises(ConflictError) as caught:
        service.create_plan(db, PROJECT, PlanCreateRequest(previous_version_id=draft.id, **data))
    assert caught.value.body.code == "plan_version_mismatch"


def test_model_scope_and_confirmation(service, db, reader, draft):
    with pytest.raises(NotFoundError):
        service.create_plan(
            db, PROJECT, PlanCreateRequest(model_version_id="missing", title="方案")
        )
    with pytest.raises(ConflictError) as caught:
        service.create_plan(
            db, PROJECT, PlanCreateRequest(model_version_id="refund-draft", title="方案")
        )
    assert caught.value.body.code == "model_unconfirmed"
    reader._models[PROJECT, "refund-v1"]["status"] = "draft"
    with pytest.raises(ConflictError) as caught:
        service.freeze_plan(db, draft.id)
    assert caught.value.body.code == "model_unconfirmed"
    assert service.get_plan(db, draft.id) == draft


def test_two_session_stale_update_and_freeze(db, sessions, service, draft):
    db.commit()
    cached = db.get(PlanVersion, draft.id)
    with sessions.begin() as other:
        saved = service.update_plan(
            other, draft.id, PlanUpdateRequest(expected_revision=1, title="左侧")
        )
    assert cached.revision == 1 and saved.revision == 2
    for operation, request in [
        (service.update_plan, PlanUpdateRequest(expected_revision=1, title="过期")),
        (service.freeze_plan, PlanFreezeRequest(expected_revision=1)),
    ]:
        with pytest.raises(ConflictError) as caught:
            operation(db, draft.id, request)
        assert caught.value.body.code == "revision_conflict"
        assert caught.value.body.detail == {"current_revision": 2}
    assert service.get_plan(db, draft.id) == saved


def test_frozen_is_read_only(service, db, draft):
    frozen = service.freeze_plan(db, draft.id)
    for call in (
        lambda: service.update_plan(
            db, draft.id, PlanUpdateRequest(expected_revision=1, title="改名")
        ),
        lambda: service.freeze_plan(db, draft.id),
        lambda: action(service, db, draft.id, revision=2),
        lambda: action(service, db, draft.id, 2, "patch_plan_config", {}),
    ):
        with pytest.raises(ConflictError) as caught:
            call()
        assert caught.value.body.code == "plan_frozen"
    assert service.get_plan(db, draft.id) == frozen


@pytest.mark.parametrize(
    ("overrides", "issue"),
    [
        ({"task_allocations": []}, "至少需要"),
        ({"role_capacities": {"ghost": 1}}, "不存在"),
        ({"role_capacities": {"finance": 0}}, "review_rules[0]"),
        ({"role_capacities": {"support": 0}}, "无可用容量"),
    ],
)
def test_freeze_validation(service, db, draft_data, overrides, issue):
    draft_data["config"].update(overrides)
    plan = service.create_plan(db, PROJECT, PlanCreateRequest(**draft_data))
    with pytest.raises(ValidationError) as caught:
        service.freeze_plan(db, plan.id)
    assert caught.value.status_code == 422
    assert caught.value.body.code == "plan_validation_failed"
    assert any(issue in msg for msg in caught.value.body.detail["issues"])
    assert service.get_plan(db, plan.id) == plan


@pytest.mark.parametrize(
    ("handler", "role", "share", "rule", "issue"),
    [
        ("human", None, 0, {}, "必须指定岗位"),
        ("hybrid", None, 0.5, {}, "必须指定岗位"),
        ("human", "ghost", 0, {}, "不存在"),
        ("ai", "ghost", 1, {}, "不存在"),
        ("ai", None, 0, {}, "ai_share"),
        ("human", "support", 0.2, {}, "ai_share"),
        ("ai", None, 1, {"human_only": True}, "仅允许人工"),
        ("hybrid", "support", 0, {"ai_allowed": False}, "仅允许人工"),
        ("human", "support", 0.1, {"human_only": True}, "仅允许人工"),
    ],
)
def test_task_rules(service, reader, db, draft_data, handler, role, share, rule, issue):
    reader._models[PROJECT, "refund-v1"]["rules"].append({"task_type": "退款", **rule})
    draft_data["config"]["task_allocations"][0].update(
        handler_type=handler,
        role_id=role,
        ai_share=share,
    )
    plan = service.create_plan(db, PROJECT, PlanCreateRequest(**draft_data))
    with pytest.raises(ValidationError) as caught:
        service.freeze_plan(db, plan.id)
    assert any(issue in msg for msg in caught.value.body.detail["issues"])


def test_collect_all_issues_and_optional_review(db, service, draft_data):
    config = draft_data["config"]
    config["role_capacities"] = {"finance": 0, "support": 0, "unknown": 1}
    config["review_rules"][0].update(required=False, reviewer_role_id="wrong")
    config["task_allocations"][0]["ai_share"] = 0.5
    draft = service.create_plan(db, PROJECT, PlanCreateRequest(**draft_data))
    with pytest.raises(ValidationError) as caught:
        service.freeze_plan(db, draft.id)
    assert len(caught.value.body.detail["issues"]) == 4
    config["role_capacities"] = {"finance": 0}
    config["review_rules"][0]["reviewer_role_id"] = "finance"
    config["task_allocations"][0]["handler_type"] = "hybrid"
    service.update_plan(db, draft.id, PlanUpdateRequest(expected_revision=1, config=config))
    assert service.freeze_plan(db, draft.id).version == 1


def test_action_config_patch_replace_and_note(service, db, draft):
    action(service, db, draft.id, 1, "patch_plan_config", {"notes": {"x": 1}})
    patched = service.get_plan(db, draft.id)
    assert patched.config.notes == {"x": 1}
    assert patched.config.task_allocations == draft.config.task_allocations
    action(service, db, draft.id, 2, "update_plan_config", {"assumptions": ["估算"]})
    action(service, db, draft.id, 3, "update_plan_change_note", "说明")
    current = service.get_plan(db, draft.id)
    assert current.revision == 4 and current.change_note == "说明"
    assert current.config.assumptions == ["估算"] and not current.config.task_allocations


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        ("unknown", "标题"),
        ("update_plan_title", "  "),
        ("update_plan_title", 1),
        ("update_plan_change_note", False),
        ("update_plan_config", None),
        ("update_plan_config", {"role_capacities": {"support": -1}}),
        ("patch_plan_config", []),
        ("patch_plan_config", {"unknown": 1}),
    ],
)
def test_invalid_actions(service, db, draft, kind, value):
    with pytest.raises(ValidationError) as caught:
        action(service, db, draft.id, 1, kind, value)
    assert caught.value.body.code == "validation_error"
    assert service.get_plan(db, draft.id) == draft


def test_action_auth_before_validation(service, db, auth, draft):
    with pytest.raises(NotFoundError):
        action(service, db, draft.id, user="B")
    auth.switch_user("B")
    with pytest.raises(NotFoundError):
        action(service, db, draft.id, kind="invalid", user="B")
    auth.switch_user(None)
    with pytest.raises(UnauthorizedError):
        action(service, db, "missing")


# The caller owns both the persistent receipt and the plan change.
cards = Table(
    "assistant_actions_stub",
    MetaData(),
    Column("id", String, primary_key=True),
    Column("status", String, nullable=False),
    Column("final_value", String, nullable=False),
    Column("receipt", JSON),
)


@pytest.fixture
def card(db):
    cards.create(db.get_bind())
    db.execute(cards.insert().values(id="k1", status="pending", final_value="试点版"))
    for key in ("p7", "p8"):
        db.add(
            PlanVersion(
                id=key,
                project_id=PROJECT,
                model_version_id="refund-v1",
                series_id=key,
                title="原值",
                revision=3,
            )
        )
    db.commit()


def apply_card(db, service):
    card = db.execute(select(cards).where(cards.c.id == "k1").with_for_update()).one()
    if card.status == "applied":
        return PlanActionResult.model_validate(card.receipt)
    receipt = action(service, db, value=card.final_value)
    db.execute(
        cards.update()
        .where(cards.c.id == "k1")
        .values(
            status="applied",
            receipt=receipt.model_dump(mode="json"),
        )
    )
    return receipt


def test_card_edit_apply_and_retry_across_sessions(service, sessions, card):
    with sessions.begin() as db:
        db.execute(cards.update().values(final_value="华南试点版"))
        result = apply_card(db, service)
        assert result.model_dump() == {
            "action_id": "k1",
            "status": "applied",
            "target": {"type": "plan", "id": "p7", "revision": 4},
        }
    with sessions.begin() as db:
        assert apply_card(db, service) == result
        p7, p8 = (service.get_plan(db, key) for key in ("p7", "p8"))
        assert (p7.title, p7.revision) == ("华南试点版", 4)
        assert (p8.title, p8.revision) == ("原值", 3)
        service.update_plan(db, "p7", PlanUpdateRequest(expected_revision=4, title="后续编辑"))
    with sessions.begin() as db:
        assert apply_card(db, service).target.revision == 4
        assert service.get_plan(db, "p7").revision == 5


def test_card_conflict_preserves_left_edit(service, db, card):
    service.update_plan(db, "p7", PlanUpdateRequest(expected_revision=3, title="左侧编辑"))
    db.commit()
    with pytest.raises(ConflictError) as caught:
        apply_card(db, service)
    assert caught.value.body.detail == {"current_revision": 4}
    db.rollback()
    assert db.scalar(select(cards.c.status)) == "pending"
    assert service.get_plan(db, "p7").title == "左侧编辑"


def test_card_failure_rolls_back_plan_and_receipt(service, db, sessions, card):
    with pytest.raises(IntegrityError):
        db.execute(cards.update().values(final_value="华南试点版"))
        assert apply_card(db, service).target.revision == 4
        assert service.get_plan(db, "p7").title == "华南试点版"
        db.execute(cards.update().values(status=None))  # actual NOT NULL failure
    db.rollback()
    with sessions() as fresh:
        restored = service.get_plan(fresh, "p7")
        assert (restored.title, restored.revision) == ("原值", 3)
        row = fresh.execute(select(cards)).one()
        assert (row.status, row.final_value, row.receipt) == ("pending", "试点版", None)


def test_concurrent_freezes_in_same_series(service, draft, db, sessions):
    fork = service.create_plan(db, PROJECT, PlanCreateRequest(previous_version_id=draft.id))
    db.commit()
    barrier = Barrier(2)

    def freeze(plan_id):
        with sessions.begin() as session:
            barrier.wait(timeout=5)
            return service.freeze_plan(session, plan_id).version

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(freeze, [draft.id, fork.id])) == [1, 2]


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "frozen", "version": None},
        {"status": "draft", "version": 1},
        {"status": "frozen", "version": 0},
        {"revision": -1},
        {"previous_version_id": "missing"},
    ],
)
def test_database_rejects_invalid_rows(db, draft, changes):
    with pytest.raises(IntegrityError):
        db.execute(update(PlanVersion).values(**changes))


def test_database_rejects_duplicate_series_version(db, draft, service):
    service.freeze_plan(db, draft.id)
    fork = service.create_plan(db, PROJECT, PlanCreateRequest(previous_version_id=draft.id))
    with pytest.raises(IntegrityError):
        db.execute(
            update(PlanVersion).where(PlanVersion.id == fork.id).values(status="frozen", version=1)
        )


def test_simultaneous_clicks_return_the_same_receipt(card, sessions, service):
    barrier = Barrier(2)

    def click():
        with sessions.begin() as db:
            barrier.wait(timeout=5)
            # SQLite ignores SELECT FOR UPDATE. The caller must acquire
            # its write lock before reading the persisted card.
            db.connection().exec_driver_sql("BEGIN IMMEDIATE")
            return apply_card(db, service)

    with ThreadPoolExecutor(2) as pool:
        requests = [pool.submit(click) for _ in range(2)]
        first, second = [request.result(timeout=10) for request in requests]
    assert first == second and first.target.revision == 4
    with sessions() as db:
        assert service.get_plan(db, "p7").revision == 4


def test_freeze_without_revision_cannot_publish_an_unchecked_edit(
    service,
    reader,
    sessions,
    draft,
    db,
    monkeypatch,
):
    db.commit()
    read_model = reader.get_confirmed_model

    def edit_during_validation(project_id, model_version_id):
        with sessions.begin() as other:
            service.update_plan(other, draft.id, PlanUpdateRequest(expected_revision=1, config={}))
        return read_model(project_id, model_version_id)

    monkeypatch.setattr(reader, "get_confirmed_model", edit_during_validation)
    with pytest.raises(ConflictError) as caught:
        service.freeze_plan(db, draft.id)
    assert caught.value.body.code == "revision_conflict"
    assert caught.value.body.detail == {"current_revision": 2}
    plan = service.get_plan(db, draft.id)
    assert plan.status == "draft" and not plan.config.task_allocations


def test_delete_restricted_when_another_version_references_source(service, db, draft):
    service.create_plan(db, PROJECT, PlanCreateRequest(previous_version_id=draft.id))
    db.delete(db.get(PlanVersion, draft.id))
    with pytest.raises(IntegrityError):
        db.flush()


def test_history_tie_breaker(db, service, card):
    # Identical timestamps still yield deterministic pages.
    db.execute(update(PlanVersion).values(saved_at=db.get(PlanVersion, "p7").saved_at))
    assert [
        service.list_plans(db, PROJECT, PlanListQuery(page=page, page_size=1)).items[0].id
        for page in (1, 2)
    ] == ["p8", "p7"]
