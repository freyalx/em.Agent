"""Evidence and frozen report APIs for the project and personal history views."""

from collections.abc import Iterator
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..experiments.models import Experiment
from ..plans.router import get_db, register_contract_error_handlers
from ..zpj_contracts import (
    ErrorBody,
    NotFoundError,
    Page,
    PageParams,
    ReportDetail,
    ReportPage,
)
from .models import Report
from .schemas import (
    FindingCreateRequest,
    FindingDetail,
    FindingListQuery,
    ReportCreateRequest,
)
from .service import ReportService

__all__ = ["get_db", "get_report_service", "register_contract_error_handlers", "router"]

router = APIRouter(
    prefix="/api/v1",
    tags=["reports"],
    responses={code: {"model": ErrorBody} for code in (401, 404, 409, 422)},
)


def get_report_service() -> ReportService:
    raise NotImplementedError("Provide ReportService with request-scoped authentication")


Service = Annotated[ReportService, Depends(get_report_service)]


def _transaction(
    request: Request, service: Service, db: Annotated[Session, Depends(get_db)]
) -> Iterator[Session]:
    try:
        user = service.auth.current_user
        for param, table in (("experiment_id", Experiment), ("report_id", Report)):
            if param in request.path_params:
                project = db.scalar(
                    select(table.project_id).where(table.id == request.path_params[param])
                )
                if project is None:
                    raise NotFoundError()
                service.auth.assert_project_owner(project, user.user_id)
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise


DB = Annotated[Session, Depends(_transaction, scope="function")]


@router.get("/experiments/{experiment_id}/findings")
def list_findings(
    experiment_id: str, db: DB, service: Service, query: Annotated[FindingListQuery, Query()]
) -> Page[FindingDetail]:
    return service.list_findings(db, experiment_id, query)


@router.post("/experiments/{experiment_id}/findings", status_code=201)
def create_finding(
    experiment_id: str, payload: FindingCreateRequest, db: DB, service: Service
) -> FindingDetail:
    return service.create_finding(db, experiment_id, payload)


@router.post("/experiments/{experiment_id}/reports", status_code=201)
def create_report(
    experiment_id: str, payload: ReportCreateRequest, db: DB, service: Service
) -> ReportDetail:
    return service.create_report(db, experiment_id, payload)


@router.get("/reports/{report_id}")
def get_report(report_id: str, db: DB, service: Service) -> ReportDetail:
    return service.get_report(db, report_id)


@router.get("/me/reports")
def list_my_reports(db: DB, service: Service, query: Annotated[PageParams, Query()]) -> ReportPage:
    return service.list_my_reports(db, query)
