"""Join authorized comparison rows to their frozen allocations and canonical replay."""

from app.integrations.bottleneck_advisor import (
    aggregate_events,
    analyze_experiment_insights,
)
from app.modules.zpj_contracts import Schema, ValidationError
from pydantic import JsonValue
from sqlalchemy import select

from ..plans.models import PlanVersion
from .models import Run
from .replay import ReplayUnavailable, iter_run_events


class Insights(Schema):
    allocation_actuals: list[dict[str, JsonValue]]
    human_ops_breakdown: list[dict[str, JsonValue]]
    cost_perspectives: list[dict[str, JsonValue]]
    key_findings: list[dict[str, JsonValue]]
    decision_matrix: list[dict[str, JsonValue]]
    evidence_bank: dict[str, dict[str, JsonValue]]


def advisor_inputs(db, service, exp, comparison, category=None, selected=None):
    if category == "ALL":
        category = None
    if category and category not in comparison.available_business_categories:
        raise ValidationError(message="当前对比没有这个任务类型")
    model = service.model_reader.get_confirmed_model(
        exp.project_id, exp.model_version_id
    )
    configs = dict(
        db.execute(
            select(PlanVersion.id, PlanVersion.config).where(
                PlanVersion.project_id == exp.project_id,
                PlanVersion.id.in_([r.plan_version_id for r in exp.runs]),
            )
        ).all()
    )
    stages = {r.run_id: r for r in comparison.stage_distribution}
    categories = {r.run_id: r.metrics for r in comparison.category_breakdown}
    rows = []
    for row in comparison.summary:
        if row.status != "completed" or (
            selected is not None and row.run_id not in selected
        ):
            continue
        run = db.get(Run, row.run_id)
        dist = stages[row.run_id]
        note = dist.note
        events = None
        try:
            events = aggregate_events(
                e
                for e in iter_run_events(exp.project_id, run)
                if not category or e.business_category == category
            )
        except ReplayUnavailable as exc:
            note = str(exc)
        data = row.model_dump(mode="json")
        if category:
            data["metrics"] = [
                m.model_dump(mode="json")
                for m in categories[row.run_id]
                if m.business_category == category
            ]
        expected = next(
            (
                metric["sample_count"]
                for metric in data["metrics"]
                if metric["metric_key"] == "resolution_rate"
            ),
            None,
        )
        if (
            events
            and expected is not None
            and sum(events["arrivals"].values()) != expected
        ):
            events = None
            note = "回放来单数与指标不符，无法核验实际分流"
        data.update(
            config=configs[row.plan_version_id],
            events=events,
            note=note,
            stages=[s.model_dump(mode="json") for s in dist.stages],
            staffing=dist.staffing.model_dump(mode="json")
            if events and dist.staffing and not category
            else None,
        )
        rows.append(data)
    return {
        "model": {"rules": model.rules, "capacities": model.capacities},
        "runs": rows,
        "seed": exp.snapshot.seed,
    }


def insights_for(db, service, exp, comparison, category=None, selected=None):
    return analyze_experiment_insights(
        **advisor_inputs(db, service, exp, comparison, category, selected)
    )
