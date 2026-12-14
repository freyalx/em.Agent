"""HTTP boundary. The worker receives validated data only after a successful commit."""

from collections.abc import Iterator
from typing import Annotated

from app.workers.runner import SimulationWorker
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..plans.models import utcnow
from ..plans.router import get_db, register_contract_error_handlers
from ..zpj_contracts import ContractError, ErrorBody, NotFoundError, Page
from .models import Experiment, Run
from .schemas import (
    ComparisonQuery,
    ExperimentComparisonResponse,
    ExperimentCreateRequest,
    ExperimentDetail,
    ExperimentListQuery,
    ExperimentSummary,
    MyExperimentListQuery,
    SnapshotCreateRequest,
    SnapshotDetail,
)
from .service import ExperimentService

__all__ = [
    "get_db",
    "get_experiment_service",
    "get_worker",
    "register_contract_error_handlers",
    "router",
]

router = APIRouter(
    prefix="/api/v1",
    tags=["experiments"],
    responses={code: {"model": ErrorBody} for code in (401, 404, 409, 422)},
)


def get_experiment_service() -> ExperimentService:
    raise NotImplementedError("Provide ExperimentService with request-scoped auth and model reader")


def get_worker() -> SimulationWorker:
    raise NotImplementedError("Provide an application-scoped SimulationWorker")


Service = Annotated[ExperimentService, Depends(get_experiment_service)]


def _authorized_session(
    request: Request, service: Service, db: Annotated[Session, Depends(get_db)]
) -> Iterator[Session]:
    try:
        user = service.auth.current_user
        project_id = request.path_params.get("project_id")
        if "experiment_id" in request.path_params:
            project_id = db.scalar(
                select(Experiment.project_id).where(
                    Experiment.id == request.path_params["experiment_id"]
                )
            )
            if project_id is None:
                raise NotFoundError()
        if project_id is not None:
            service.auth.assert_project_owner(project_id, user.user_id)
        yield db
    except Exception:
        db.rollback()
        raise


DB = Annotated[Session, Depends(_authorized_session, scope="function")]


@router.post("/projects/{project_id}/snapshots", status_code=201)
def create_snapshot(
    project_id: str, payload: SnapshotCreateRequest, db: DB, service: Service
) -> SnapshotDetail:
    snapshot = service.create_snapshot(db, project_id, payload)
    db.commit()
    return snapshot


@router.get("/projects/{project_id}/experiments")
def list_project_experiments(
    project_id: str,
    db: DB,
    service: Service,
    query: Annotated[ExperimentListQuery, Query()],
) -> Page[ExperimentSummary]:
    return service.list_project_experiments(db, project_id, query)


class _DispatchError(ContractError):
    status_code = 503


@router.post(
    "/projects/{project_id}/experiments", status_code=201, responses={503: {"model": ErrorBody}}
)
def create_experiment(
    project_id: str,
    payload: ExperimentCreateRequest,
    db: DB,
    service: Service,
    worker: Annotated[SimulationWorker, Depends(get_worker)],
) -> ExperimentDetail:
    detail, requests = service.prepare_experiment(db, project_id, payload)
    db.commit()
    try:
        worker.submit_experiment_async(detail.id, requests)
    except RuntimeError as exc:
        # A closed executor cannot accept jobs. Do not leave an orphan queued forever.
        now = utcnow()
        reason = "后台执行器无法接收任务"
        db.execute(
            update(Run)
            .where(Run.experiment_id == detail.id, Run.status == "queued")
            .values(status="failed", failure_reason=reason, finished_at=now)
        )
        db.execute(
            update(Experiment)
            .where(Experiment.id == detail.id, Experiment.status == "queued")
            .values(status="failed", finished_at=now)
        )
        db.commit()
        raise _DispatchError("dispatch_failed", reason, {"experiment_id": detail.id}) from exc
    return detail


@router.get("/experiments")
def list_my_experiments(
    db: DB,
    service: Service,
    query: Annotated[MyExperimentListQuery, Query()],
) -> Page[ExperimentSummary]:
    return service.list_my_experiments(db, query)


@router.get("/experiments/{experiment_id}")
def get_experiment(experiment_id: str, db: DB, service: Service) -> ExperimentDetail:
    return service.get_experiment(db, experiment_id)


@router.get("/experiments/{experiment_id}/comparison")
def get_comparison(
    experiment_id: str,
    db: DB,
    service: Service,
    query: Annotated[ComparisonQuery, Query()],
) -> ExperimentComparisonResponse:
    return service.get_comparison(db, experiment_id, query)
