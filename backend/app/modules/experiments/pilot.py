"""Compare paired trial ledgers with two reviewed runs. Never persist uploaded records."""

from collections import Counter
from statistics import fmean
from typing import Literal

from app.algorithms.decision import GOALS, pilot_brief
from app.integrations.agentsociety.schemas import NonNegative
from pydantic import Field

from ..plans.schemas import NonBlank
from ..zpj_contracts import Id, Schema, ValidationError


class TrialItem(Schema):
    task_type: NonBlank
    resolved: bool = Field(strict=True)
    wait_minutes: NonNegative
    total_minutes: NonNegative
    human_minutes: NonNegative
    human_operations: int = Field(ge=0, strict=True)
    review_wait_minutes: NonNegative


class TrialBatch(Schema):
    batch: NonBlank = Field(max_length=100)
    plan_version_id: Id
    horizon_minutes: int = Field(gt=0, strict=True)
    currency: NonBlank
    payroll: NonNegative
    ai_charge: NonNegative
    items: list[TrialItem] = Field(min_length=1, max_length=20000)


class PilotRequest(Schema):
    source: Literal["exercise", "field"]
    control: TrialBatch
    pilot: TrialBatch
    approved_shift_budget: NonNegative


def summarize(batch, snapshot):
    prices = snapshot.unit_costs
    if (
        batch.currency != prices.currency
        or batch.horizon_minutes != snapshot.horizon_minutes
    ):
        raise ValidationError(message="班次时长或币种与原对照不一致")
    counts = Counter()
    for item in snapshot.workloads:
        counts[item.task_type] += item.count
    if Counter(t.task_type for t in batch.items) != counts:
        raise ValidationError(message="每类任务单量须与原对照一致，未办结任务也须提供")
    if any(
        t.review_wait_minutes > t.wait_minutes or t.wait_minutes > t.total_minutes
        for t in batch.items
    ):
        raise ValidationError(message="复核等待不得大于总等待，总等待不得大于办结用时")
    done = [t for t in batch.items if t.resolved]
    labor = sum(t.human_minutes for t in batch.items)
    return {
        "resolution_rate": len(done) / len(batch.items),
        "wait_minutes": fmean(t.wait_minutes for t in done) if done else None,
        "response_time_minutes": fmean(t.total_minutes for t in done) if done else None,
        "review_wait_minutes": sum(t.review_wait_minutes for t in batch.items),
        "human_minutes": labor,
        "human_operations": sum(t.human_operations for t in batch.items),
        "operating_cost": labor * prices.human_hourly_cost / 60 + batch.ai_charge
        if prices.human_hourly_cost is not None
        else None,
        "shift_budget": batch.payroll + batch.ai_charge,
    }


def assess_pilot(payload, exp, review):
    if review["status"] != "verified" or not review.get("briefs"):
        raise ValidationError(
            message="请先完成业务对照和独立复核。历史回测不能用作试点。"
        )
    control, pilot = payload.control, payload.pilot
    if control.batch == pilot.batch or control.plan_version_id == pilot.plan_version_id:
        raise ValidationError(message="请分别提供参照与试点的不同批次和方案版本")
    plans = {r.plan_version_id: r for r in exp.runs}
    if (
        control.plan_version_id != exp.baseline_plan_version_id
        or pilot.plan_version_id not in plans
    ):
        raise ValidationError(message="请沿用本次实验的参照和候选版本")
    batches = (control, pilot)
    snapshot = exp.snapshot.conditions
    rows = [summarize(b, snapshot) for b in batches]
    target = review["design"]["objective"]
    metric, label, unit = GOALS[target]
    scope = f"pilot/{exp.id}"
    evidence = {}
    comparisons = []
    for batch, actual in zip(batches, rows, strict=True):
        ref = plans[batch.plan_version_id]
        human = rows[0]["human_minutes"]
        actual["relative_human_load"] = (
            actual["human_minutes"] / human if human else None
        )
        for key in {target, "budget", "resolution_rate"}:
            field, _, u = GOALS[key]
            if actual[field] is not None:
                evidence[ref.id + "/" + field] = {
                    "subject": ref.id,
                    "metric": field,
                    "value": actual[field],
                    "scope": scope,
                    "unit": u or batch.currency,
                }
        simulated = review["evidence"].get(ref.id + "/" + metric, {}).get("value")
        observed = actual[metric]
        comparisons.append(
            {
                "batch": batch.batch,
                "plan_version_id": ref.plan_version_id,
                "run_id": ref.id,
                "simulated": simulated,
                "observed": observed,
                "delta": observed - simulated
                if None not in (observed, simulated)
                else None,
                "resolution_rate": actual["resolution_rate"],
                "shift_budget": actual["shift_budget"],
            }
        )
    brief = pilot_brief(
        evidence, comparisons[0]["run_id"], comparisons[1]["run_id"], target, scope
    )
    reason = brief["reason"]
    if brief["decision"] == "pilot_candidate":
        reason = "主指标改善且解决率没有下降，整班开支未增加。可交由负责人复核。"
    status = "review" if brief["decision"] == "pilot_candidate" else "hold"
    if rows[1]["shift_budget"] > payload.approved_shift_budget:
        status = "hold"
        reason = "试点整班开支已超过批准上限，暂停扩围。" + (
            "解决率也低于参照。"
            if rows[1]["resolution_rate"] < rows[0]["resolution_rate"]
            else ""
        )
    if payload.source == "exercise":
        status = "exercise"
    source = (
        "合成演练"
        if payload.source == "exercise"
        else "用户提供的现场台账，真实性待人工核对"
    )
    return {
        "source": payload.source,
        "status": status,
        "metric": metric,
        "unit": unit or control.currency,
        "comparisons": comparisons,
        "approved_shift_budget": payload.approved_shift_budget,
        "summary": f"{source}。对照指标为{label}。{reason} 相同单量不代表难度相同，不能据此确定因果或自动扩大部署。",
    }
