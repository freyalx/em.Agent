from typing import Annotated

from app.core.dependencies import DB, Auth, paginate
from app.integrations.llm.meter import task_budget
from app.integrations.llm.runtime import resolve_settings
from app.modules.plans.models import PlanVersion
from app.modules.zpj_contracts import ConflictError, Page, PageParams, ValidationError
from fastapi import APIRouter, Query, Request
from sqlalchemy import func, select

from ecosystem_assets import check_plan

from .models import ModelVersion
from .profile import confirmed_denials
from .schemas import Expected, ModelContent, ModelCreate, ModelUpdate, ModelView
from .service import Reader, extract, issues, view

router = APIRouter(prefix="/api/v1", tags=["业务建模"])


@router.get("/projects/{project_id}/models")
def versions(
    project_id: str, auth: Auth, db: DB, query: Annotated[PageParams, Query()]
) -> Page[ModelView]:
    auth.project(project_id)
    stmt = (
        select(ModelVersion)
        .filter_by(project_id=project_id)
        .order_by(ModelVersion.version.desc())
    )
    page = paginate(db, stmt, query, ModelView)
    for item in page.items:
        item.issues = issues(item.content)
    return page


@router.post("/projects/{project_id}/models", status_code=201)
def create_model(
    project_id: str, body: ModelCreate, request: Request, db: DB, auth: Auth
) -> ModelView:
    project = auth.project(project_id)
    reader = Reader(auth)
    previous = (
        reader.load(body.previous_version_id, project_id)
        if body.previous_version_id
        else None
    )
    if previous and previous.status != "confirmed":
        raise ConflictError("model_unconfirmed", "从已确认版本另存，草稿请直接修改")
    content = body.content or ModelContent.model_validate(
        previous.content if previous else {}
    )
    if body.extract:
        if body.content:
            raise ValidationError(message="生成和提交内容请选择一种")
        revision = project.revision
        budget = task_budget()
        content = extract(
            resolve_settings(request.app.state, auth.current_user.user_id),
            project.draft,
            db,
            project_id,
            body.document_ids,
            budget,
        )
        if auth.project(project_id, lock=True).revision != revision:
            raise ConflictError(
                "revision_conflict",
                "课题已变更，请重新提取",
                current_revision=project.revision,
            )
    elif body.document_ids:
        raise ValidationError(message="选取资料生成草稿时请设置 extract=true")
    auth.project(project_id, lock=True)
    version = 1 + (
        db.scalar(
            select(func.max(ModelVersion.version)).filter_by(project_id=project_id)
        )
        or 0
    )
    row = ModelVersion(
        project_id=project_id,
        content=content.model_dump(),
        previous_version_id=body.previous_version_id,
        version=version,
    )
    db.add(row)
    db.flush()
    reader.save(row, content)
    db.commit()
    result = view(row)
    if body.extract:
        result.budget = budget.summary()
    return result


class ModelWithPlans(ModelView):
    policy_feedback: list[str]
    plan_checks: dict[str, dict]


@router.get("/models/{model_id}")
def get_model(model_id: str, auth: Auth) -> ModelWithPlans:
    model = view(Reader(auth).load(model_id))
    plans = auth.db.scalars(
        select(PlanVersion).filter_by(
            model_version_id=model_id, project_id=model.project_id
        )
    )
    return ModelWithPlans(
        **model.model_dump(),
        policy_feedback=confirmed_denials(model),
        plan_checks={
            p.id: {
                "config": p.config,
                **check_plan(model.content.model_dump(), p.config),
            }
            for p in plans
        },
    )


@router.patch("/models/{model_id}")
def update_model(model_id: str, body: ModelUpdate, auth: Auth, db: DB) -> ModelView:
    row = Reader(auth).update(model_id, body.expected_revision, body.content)
    db.commit()
    return view(row)


@router.post("/models/{model_id}/confirm")
def confirm_model(model_id: str, body: Expected, auth: Auth, db: DB) -> ModelView:
    row = Reader(auth).update(model_id, body.expected_revision)
    db.commit()
    return view(row)
