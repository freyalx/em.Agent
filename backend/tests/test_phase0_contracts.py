"""Standalone tests for v0.3, without importing a shared application or DB."""

import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

# A bare pytest invocation adds tests/ to sys.path, but not backend/.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.modules.zpj_contracts import (
    AuthContext,
    ConfirmedModel,
    ConfirmedModelReader,
    ConflictError,
    ErrorBody,
    NotFoundError,
    PageParams,
    PlanActionResult,
    ReportDetail,
    ReportPage,
    ReportPath,
    RetestActionResult,
    UnauthorizedError,
)
from zpj_stubs import FakeAuthProvider, FakeConfirmedModelReader

sys.path.pop(0)


def test_unauthenticated_session():
    auth: AuthContext = FakeAuthProvider()
    with pytest.raises(UnauthorizedError) as caught:
        _ = auth.current_user
    assert caught.value.status_code == 401
    assert caught.value.body.model_dump() == {
        "code": "unauthorized",
        "message": "请先登录",
        "detail": None,
    }
    with pytest.raises(UnauthorizedError):
        auth.assert_project_owner("project-a", "A")


def test_owner_switch_and_logout():
    auth = FakeAuthProvider("A")
    assert auth.current_user.model_dump() == {
        "user_id": "A",
        "email": "A@example.test",
        "nickname": "用户A",
    }
    auth.assert_project_owner("project-a", "A")
    auth.switch_user("B")
    auth.assert_project_owner("project-b", "B")
    for project, claimed_user in [("project-a", "B"), ("project-a", "A"), ("missing", "B")]:
        with pytest.raises(NotFoundError) as caught:
            auth.assert_project_owner(project, claimed_user)
        assert caught.value.status_code == 404
        assert caught.value.body == ErrorBody(code="not_found", message="资源不存在", detail=None)
    auth.switch_user(None)
    with pytest.raises(UnauthorizedError):
        _ = auth.current_user


def test_confirmed_model_is_a_snapshot():
    reader: ConfirmedModelReader = FakeConfirmedModelReader()
    model = reader.get_confirmed_model("project-a", "refund-v1")
    assert (model.id, model.project_id, model.version, model.status) == (
        "refund-v1",
        "project-a",
        1,
        "confirmed",
    )
    assert model.workflow["name"] == "电商售后退款"
    assert model.roles and model.rules and model.capacities
    model.roles[0]["name"] = "改写"
    assert reader.get_confirmed_model("project-a", "refund-v1").roles[0]["name"] == "售后客服"
    with pytest.raises(ValidationError):
        ConfirmedModel.model_validate({**model.model_dump(), "status": "draft"})


def test_draft_and_wrong_project():
    reader = FakeConfirmedModelReader()
    with pytest.raises(ConflictError) as caught:
        reader.get_confirmed_model("project-a", "refund-draft")
    assert caught.value.status_code == 409
    assert caught.value.body.code == "model_unconfirmed"
    for model_id in ("refund-v1", "refund-draft", "missing"):
        with pytest.raises(NotFoundError):
            reader.get_confirmed_model("project-b", model_id)


def test_revision_conflict_requires_current_revision():
    with pytest.raises(ValueError, match="current_revision"):
        ConflictError("revision_conflict", "请重新核对")
    error = ConflictError("revision_conflict", "请重新核对", current_revision=4)
    assert error.status_code == 409
    assert error.body.model_dump() == {
        "code": "revision_conflict",
        "message": "请重新核对",
        "detail": {"current_revision": 4},
    }


@pytest.mark.parametrize("code", ["plan_frozen", "plan_version_mismatch"])
def test_plan_conflicts(code):
    error = ConflictError(code, "方案不可写")
    assert error.status_code == 409
    assert error.body.code == code


@pytest.mark.parametrize("params", [{"page": 0}, {"page_size": 0}, {"page_size": 101}])
def test_page_bounds(params):
    with pytest.raises(ValidationError):
        PageParams(**params)


def test_my_reports_and_detail():
    assert PageParams().model_dump() == {"page": 1, "page_size": 20}
    assert PageParams.model_validate({"page": "2", "page_size": "100"}).page_size == 100
    summary = {
        "id": "r1",
        "project_id": "project-a",
        "experiment_id": "e1",
        "title": "退款复盘",
        "created_at": "2026-12-14T12:00:00Z",
    }
    page = {"items": [summary], "total": 1, "page": 1, "page_size": 20}
    assert ReportPage.model_validate(page).model_dump(mode="json") == page
    assert ReportPath(id="r1").id == page["items"][0]["id"]
    detail = {**summary, "body": "依据运行记录", "run_ids": ["run1"]}
    assert ReportDetail.model_validate(detail).model_dump(mode="json") == detail
    with pytest.raises(ValidationError):
        ReportDetail.model_validate(summary)
    with pytest.raises(ValidationError):
        PageParams.model_validate({"user_id": "B"})


def test_applied_actions_match_v03():
    plan = {
        "action_id": "k1",
        "status": "applied",
        "target": {"type": "plan", "id": "p7", "revision": 4},
    }
    retest = {
        "action_id": "k2",
        "status": "applied",
        "target": {"type": "experiment", "id": "e2"},
    }
    assert PlanActionResult.model_validate(plan).model_dump() == plan
    assert RetestActionResult.model_validate(retest).model_dump() == retest
    with pytest.raises(ValidationError):
        PlanActionResult.model_validate(retest)
    with pytest.raises(ValidationError):
        RetestActionResult.model_validate(plan)
    del plan["target"]["revision"]
    with pytest.raises(ValidationError):
        PlanActionResult.model_validate(plan)


@pytest.mark.parametrize("revision", [-1, True, "3"])
def test_invalid_revision_detail(revision):
    with pytest.raises(ValidationError, match="current_revision"):
        ErrorBody(code="revision_conflict", message="请核对", detail={"current_revision": revision})


def test_report_timestamp_requires_timezone():
    with pytest.raises(ValidationError, match="created_at"):
        ReportDetail(
            id="r1",
            project_id="project-a",
            experiment_id="e1",
            title="退款复盘",
            created_at="2026-12-14T12:00:00",
            body="依据运行记录",
            run_ids=["run1"],
        )
