"""Mount the router and override get_db/get_plan_service in the host app."""

from collections.abc import Iterator
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..zpj_contracts import (
    ContractError,
    ErrorBody,
    NotFoundError,
    Page,
    ValidationError,
)
from .models import PlanVersion
from .schemas import (
    PlanCreateRequest,
    PlanDetail,
    PlanExportPayload,
    PlanFreezeRequest,
    PlanListQuery,
    PlanSummary,
    PlanUpdateRequest,
)
from .service import PlanService

router = APIRouter(
    prefix="/api/v1",
    tags=["plans"],
    responses={code: {"model": ErrorBody} for code in (401, 404, 409, 422)},
)


def get_db() -> Session:
    raise NotImplementedError("Provide a request-scoped SQLAlchemy session")


def get_plan_service() -> PlanService:
    raise NotImplementedError("Provide PlanService with request-scoped auth and a model reader")


Service = Annotated[PlanService, Depends(get_plan_service)]


def _transaction(
    request: Request, service: Service, db: Annotated[Session, Depends(get_db)]
) -> Iterator[Session]:
    try:
        # Resolve ownership before FastAPI validates query/body fields, including
        # requests with a missing revision or a malformed config.
        user = service.auth.current_user
        project_id = request.path_params.get("project_id")
        if project_id is None:
            project_id = db.scalar(
                select(PlanVersion.project_id).where(
                    PlanVersion.id == request.path_params["plan_id"]
                )
            )
            if project_id is None:
                raise NotFoundError()
        service.auth.assert_project_owner(project_id, user.user_id)
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise


# Finish the transaction before sending the HTTP response.
DB = Annotated[Session, Depends(_transaction, scope="function")]


def register_contract_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ContractError)
    async def contract_error(request: Request, exc: ContractError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=exc.body.model_dump(mode="json"))

    @app.exception_handler(RequestValidationError)
    async def request_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        issues = [{"loc": list(e["loc"]), "message": e["msg"]} for e in exc.errors()]
        return await contract_error(request, ValidationError(detail={"issues": issues}))


@router.get("/projects/{project_id}/plans")
def list_plans(
    project_id: str,
    db: DB,
    service: Service,
    query: Annotated[PlanListQuery, Query()],
) -> Page[PlanSummary]:
    return service.list_plans(db, project_id, query)


@router.post("/projects/{project_id}/plans", status_code=201)
def create_plan(
    project_id: str, payload: PlanCreateRequest, db: DB, service: Service
) -> PlanDetail:
    return service.create_plan(db, project_id, payload)


@router.get("/plans/{plan_id}")
def get_plan(plan_id: str, db: DB, service: Service) -> PlanDetail:
    return service.get_plan(db, plan_id)


@router.patch("/plans/{plan_id}")
def update_plan(plan_id: str, payload: PlanUpdateRequest, db: DB, service: Service) -> PlanDetail:
    return service.update_plan(db, plan_id, payload)


@router.post("/plans/{plan_id}/freeze")
def freeze_plan(
    plan_id: str,
    db: DB,
    service: Service,
    payload: PlanFreezeRequest | None = None,
) -> PlanDetail:
    return service.freeze_plan(db, plan_id, payload)


@router.get("/plans/{plan_id}/export")
def export_plan(plan_id: str, response: Response, db: DB, service: Service) -> PlanExportPayload:
    payload = service.export_plan(db, plan_id)
    response.headers["Content-Disposition"] = f'attachment; filename="plan-{payload.plan.id}.json"'
    return payload
