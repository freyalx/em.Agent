"""Translate reviewed business inputs into the engine's immutable workload snapshot."""

from typing import Literal

from app.integrations.agentsociety.schemas import (
    InputSnapshotData,
    NonNegative,
    Positive,
    TaskWorkloadItem,
    UnitCosts,
)
from app.modules.plans.schemas import NonBlank
from app.modules.zpj_contracts import Schema, ValidationError
from pydantic import Field


class TaskInput(Schema):
    task_type: NonBlank
    count: int = Field(ge=0, strict=True)
    human_minutes: Positive
    ai_minutes: Positive | None
    handoff_percent: float | None = Field(ge=0, le=100, allow_inf_nan=False)
    review_minutes: NonNegative | None


class Scenario(Schema):
    duration_minutes: int = Field(ge=1, strict=True)
    tasks: list[TaskInput] = Field(min_length=1)
    hourly_rate: NonNegative | None
    ai_price: NonNegative | None
    priorities: list[
        Literal[
            "response_time_minutes",
            "resolution_rate",
            "relative_human_load",
            "human_operations",
            "operating_cost",
            "wait",
            "review",
            "work",
            "budget",
        ]
    ] = Field(min_length=1, max_length=3)
    basis: NonBlank


def compile_inputs(data, model, plans, topic):
    """Bind assumptions to the actual plan versions. Never use SDK defaults for unknowns."""
    cfg = Scenario.model_validate(data)
    expected = {r["task_type"] for r in model["rules"]}
    if (
        not expected
        or len(cfg.tasks) != len(expected)
        or {t.task_type for t in cfg.tasks} != expected
    ):
        raise ValidationError(message="任务类型需与已确认的模型逐一对应")
    if not sum(t.count for t in cfg.tasks):
        raise ValidationError(message="至少需要一项有业务量的任务")
    ai_tasks, reviews = set(), set()
    for plan in plans.values():
        for allocation in plan["task_allocations"]:
            task = allocation["task_type"]
            uses_ai = allocation["ai_share"] > 0 or allocation["handler_type"] == "ai"
            if uses_ai:
                ai_tasks.add(task)
            triggers = {"all", task}
            if uses_ai:
                triggers.update(("ai_handled", "ai_task:" + task))
            if any(
                r["required"] and r["trigger"] in triggers for r in plan["review_rules"]
            ):
                reviews.add(task)
    items = []
    for t in cfg.tasks:
        ai = t.task_type in ai_tasks
        if ai and (t.ai_minutes is None or t.handoff_percent is None):
            raise ValidationError(message=f"请补充{t.task_type}的 AI 耗时和转人工比例")
        if not ai and (t.ai_minutes is not None or t.handoff_percent):
            raise ValidationError(message=f"{t.task_type}没有分配给 AI，请核对输入")
        if t.task_type in reviews and not t.review_minutes:
            raise ValidationError(message=f"请补充{t.task_type}的复核耗时")
        items.append(
            TaskWorkloadItem(
                task_type=t.task_type,
                business_category=t.task_type,
                count=t.count,
                base_human_minutes=t.human_minutes,
                base_ai_minutes=t.ai_minutes or t.human_minutes,
                ai_error_rate=(t.handoff_percent or 0) / 100,
                review_minutes=t.review_minutes or 0,
            )
        )
    return InputSnapshotData(
        seed=42,
        horizon_minutes=cfg.duration_minutes,
        workloads=items,
        unit_costs=UnitCosts(
            human_hourly_cost=cfg.hourly_rate, default_ai_unit_cost=cfg.ai_price
        ),
        extra_conditions={
            "topic": topic,
            "source": cfg.basis,
            "priorities": list(dict.fromkeys(cfg.priorities)),
            "prepared_for": sorted(plans),
        },
    )
