"""Shared, synthetic refund scenario for all standalone adapter tests."""

import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app.integrations.agentsociety.schemas import (
    InputSnapshotData,
    SimulationRunRequest,
)
from app.modules.plans.schemas import PlanDetail
from zpj_stubs import FakeConfirmedModelReader

del sys.path[:2]


def scenario(label="A", *, seed=42):
    model = FakeConfirmedModelReader().get_confirmed_model("project-a", "refund-v1")
    snapshot = InputSnapshotData(
        seed=seed,
        horizon_minutes=120,
        time_bucket_minutes=60,
        workloads=[
            {
                "task_type": "退款",
                "business_category": "售后",
                "count": 80,
                "base_human_minutes": 8,
                "base_ai_minutes": 1,
                "review_minutes": 5,
                "ai_error_rate": 0.1,
            }
        ],
        unit_costs={"human_hourly_cost": 60, "default_ai_unit_cost": 0.5},
    )
    config = {
        "task_allocations": [
            {
                "task_type": "退款",
                "handler_type": "human" if label == "A" else "hybrid",
                "role_id": "support",
                "ai_share": 0 if label == "A" else 0.8,
            }
        ]
    }
    if label != "A":
        config["review_rules"] = [
            {"name": "退款复核", "trigger": "all", "reviewer_role_id": "finance"}
        ]
    if label == "C":
        config["role_capacities"] = {"finance": 4}
    now = datetime(2026, 1, 1, tzinfo=UTC)
    plan = PlanDetail(
        id=label,
        project_id=model.project_id,
        model_version_id=model.id,
        series_id=label,
        previous_version_id=None,
        title=label,
        status="frozen",
        version=1,
        revision=2,
        change_note="",
        created_at=now,
        saved_at=now,
        config=config,
    )
    return SimulationRunRequest(
        project_id=model.project_id,
        experiment_id="exp",
        run_id="run-" + label,
        model=model,
        plan=plan,
        snapshot=snapshot,
        is_baseline=label == "A",
    )
