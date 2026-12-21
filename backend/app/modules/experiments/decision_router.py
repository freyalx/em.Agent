"""Workspace endpoints kept separate from the original standalone API."""

from app.integrations.agentsociety.schemas import InputSnapshotData
from fastapi import APIRouter, Query
from sqlalchemy import select

from ..assistant.models import Conversation, Message
from ..plans.models import PlanVersion
from ..zpj_contracts import ConflictError, NotFoundError
from .insights import Insights, insights_for
from .models import Experiment, InputSnapshot, Run
from .replay import ReplayUnavailable
from .router import DB, Service
from .schemas import ComparisonQuery
from .timeline import Timeline, build_timeline

router = APIRouter(prefix="/api/v1", tags=["决策洞察"])


@router.get("/experiments/{experiment_id}/insights")
def insights(
    experiment_id: str, db: DB, service: Service, business_category: str | None = None
) -> Insights:
    exp = service.get_experiment(db, experiment_id)
    comparison = service.get_comparison(
        db, experiment_id, ComparisonQuery(business_category=business_category)
    )
    return Insights.model_validate(
        insights_for(db, service, exp, comparison, business_category)
    )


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
