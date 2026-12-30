"""Pilot ledgers may support a human review, never automatic rollout."""

from types import SimpleNamespace as Obj

import pytest
from app.modules.experiments.pilot import PilotRequest, assess_pilot
from app.modules.zpj_contracts import ValidationError


def test_trial_checks_completeness_quality_and_spending():
    def batch(plan, wait):
        item = {
            "task_type": "核对",
            "resolved": True,
            "total_minutes": 10,
            "human_minutes": 3,
            "wait_minutes": wait,
            "human_operations": 1,
            "review_wait_minutes": 1,
        }
        return {
            "batch": plan,
            "plan_version_id": plan,
            "horizon_minutes": 60,
            "currency": "CNY",
            "payroll": 100,
            "ai_charge": 0,
            "items": [item, item.copy()],
        }

    data = PilotRequest(
        source="field",
        control=batch("a", 6),
        pilot=batch("b", 3),
        approved_shift_budget=100,
    )
    cond = Obj(
        unit_costs=Obj(currency="CNY", human_hourly_cost=20),
        horizon_minutes=60,
        workloads=[Obj(task_type="核对", count=2)],
    )
    exp = Obj(
        id="test",
        baseline_plan_version_id="a",
        snapshot=Obj(conditions=cond),
        runs=[Obj(plan_version_id=k, id=k) for k in "ab"],
    )
    checked = {
        "status": "verified",
        "briefs": [{}],
        "design": {"objective": "wait"},
        "evidence": {"b/wait_minutes": {"value": 4}},
    }
    with pytest.raises(ValidationError):
        assess_pilot(data, exp, checked | {"status": "blocked"})
    decision = assess_pilot(data, exp, checked)
    assert decision["status"] == "review"
    assert decision["comparisons"][1]["delta"] == -1
    data.pilot.items[0].resolved = False
    assert assess_pilot(data, exp, checked)["status"] == "hold"
    data.pilot.ai_charge = 1
    result = assess_pilot(data, exp, checked)
    assert "解决率" in result["summary"] and "超过" in result["summary"]
    data.pilot.items.pop()
    with pytest.raises(ValidationError):
        assess_pilot(data, exp, checked)
