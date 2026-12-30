"""Workspace endpoints kept separate from the original standalone API."""

from typing import Literal

from app.integrations.agentsociety.schemas import InputSnapshotData
from fastapi import APIRouter, Query, Request
from sqlalchemy import select

from ..assistant.models import Conversation, Message
from ..plans.models import PlanVersion
from ..zpj_contracts import ConflictError, NotFoundError, ValidationError
from .calibration import CalibrationRequest, check_manual, fit, link_recheck
from .insights import Insights, insights_for
from .models import Experiment, InputSnapshot, Run
from .pilot import PilotRequest, assess_pilot
from .replay import ReplayUnavailable
from .router import DB, Service
from .schemas import ComparisonQuery, SnapshotCreateRequest
from .service import _frozen_plans
from .timeline import Timeline, build_timeline

router = APIRouter(prefix="/api/v1", tags=["决策洞察"])


@router.post("/projects/{project_id}/calibration")
def calibrate(
    project_id: str, payload: CalibrationRequest, db: DB, service: Service
) -> SnapshotCreateRequest:
    """Preview a historical backtest. Do not store observations or start runs."""
    model = service.model_reader.get_confirmed_model(
        project_id, payload.model_version_id
    )
    plans = _frozen_plans(db, project_id, model.id, [payload.baseline_plan_version_id])
    if payload.role_calendars.keys() - model.capacities.keys():
        raise ValidationError(message="请核对回测排班的岗位编号")
    config = plans[payload.baseline_plan_version_id].config
    role = (
        config["task_allocations"][0].get("role_id")
        if config["task_allocations"]
        else None
    )
    staff = (model.capacities | config.get("role_capacities", {})).get(role)
    draft = fit(payload, role=role, staff=staff)
    check_manual(plans.values(), {w.task_type for w in draft.conditions.workloads})
    if payload.previous_experiment_id:
        parent = service.get_experiment(db, payload.previous_experiment_id)
        if parent.project_id != project_id:
            raise NotFoundError()
        if parent.status != "completed":
            raise ValidationError(message="请先完成原回测")
        link_recheck(payload, draft, parent)
    return draft


@router.get("/experiments/{experiment_id}/insights")
def insights(
    experiment_id: str, db: DB, service: Service, business_category: str | None = None
) -> Insights:
    exp = service.get_experiment(db, experiment_id)
    comparison = service.get_comparison(
        db, experiment_id, ComparisonQuery(business_category=business_category)
    )
    result = insights_for(db, service, exp, comparison, business_category)
    from .review import review_before_advice

    checked = review_before_advice(db, service, exp)
    if checked and checked["status"] == "returned":
        result["decision_matrix"] = []
        result["key_findings"] = [
            {
                "kind": "calibration"
                if "calibration" in exp.snapshot.conditions.extra_conditions
                else "review",
                "observation": i["reason"],
                "hypothesis": f"请由{i['owner']}核对 {i['stage']} 的依据，已暂停自动推荐。",
                "evidence_ids": [],
                "suggested_retest": None,
            }
            for i in checked["feedback"]
        ]
    elif checked and checked.get("calibration_note"):
        result["decision_matrix"] = []
        result["key_findings"] = [
            {
                "kind": "calibration",
                "observation": checked["calibration_note"],
                "evidence_ids": [],
                "suggested_retest": None,
            }
        ]
    return Insights.model_validate(result)


@router.get("/experiments/{experiment_id}/review")
def review(
    experiment_id: str,
    request: Request,
    db: DB,
    service: Service,
    mode: Literal["full", "changes"] = "full",
) -> dict:
    """Independently recheck a completed comparison. Never start a new run."""
    from .review import review_experiment

    exp = service.get_experiment(db, experiment_id)
    return review_experiment(
        db, service, exp, request.app.state.settings.orchestrator, mode
    )


@router.post("/experiments/{experiment_id}/pilot-review")
def pilot_review(
    experiment_id: str, payload: PilotRequest, db: DB, service: Service
) -> dict:
    """Compare two equally scoped, anonymous batches. No rollout or model calls."""
    from .review import review_experiment

    exp = service.get_experiment(db, experiment_id)
    if exp.status != "completed" or any(
        not r.execution or r.execution.engine != "agentsociety2" for r in exp.runs
    ):
        raise ValidationError(message="请使用已完成的真实沙盘实验")
    checked = review_experiment(db, service, exp, "direct", "full")
    return assess_pilot(payload, exp, checked)


@router.get("/runs/{run_id}/timeline")
def timeline(
    run_id: str,
    db: DB,
    service: Service,
    buckets: int = Query(24, ge=10, le=60),
    include_workflow: bool = False,
) -> Timeline:
    row = db.execute(
        select(Run, Experiment, PlanVersion, InputSnapshot)
        .join(Experiment, Experiment.id == Run.experiment_id)
        .join(PlanVersion, PlanVersion.id == Run.plan_version_id)
        .join(InputSnapshot, InputSnapshot.id == Experiment.snapshot_id)
        .where(
            Run.id == run_id,
            PlanVersion.project_id == Experiment.project_id,
            InputSnapshot.project_id == Experiment.project_id,
        )
    ).one_or_none()
    if not row:
        raise NotFoundError()
    run, exp, plan, snapshot = row
    if run.status != "completed":
        raise ConflictError("run_not_completed", "仅已完成的运行支持动态回放")
    model = service.model_reader.get_confirmed_model(
        exp.project_id, exp.model_version_id
    )
    horizon = InputSnapshotData.model_validate(snapshot.conditions).horizon_minutes
    try:
        result = build_timeline(exp.project_id, run, plan, model, horizon, buckets)
    except ReplayUnavailable as exc:
        raise ConflictError("replay_unavailable", str(exc)) from exc
    if include_workflow:
        # Reports can be reopened outside the workspace. Never create a chat on read.
        result.workflow = db.scalar(
            select(Message.context["workflow"])
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(
                Conversation.project_id == exp.project_id,
                Conversation.user_id == service.auth.current_user.user_id,
                Message.role == "assistant",
                Message.context["experiment_id"].as_string() == exp.id,
                Message.context["workflow"]["provider"].as_string() == "openJiuwen",
            )
            .order_by(Message.seq.desc())
            .limit(1)
        )
    return result
