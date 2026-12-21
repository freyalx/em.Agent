"""Workspace endpoints kept separate from the original standalone API."""

from fastapi import APIRouter

from .insights import Insights, insights_for
from .router import DB, Service
from .schemas import ComparisonQuery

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
