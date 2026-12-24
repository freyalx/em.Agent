"""Translate reviewed business inputs into the engine's immutable workload snapshot."""

from typing import Literal

from app.integrations.agentsociety.schemas import (
    InputSnapshotData,
    NonNegative,
    Positive,
    RetryRates,
    RoleCalendar,
    TaskWorkloadItem,
    UnitCosts,
)
from app.modules.plans.schemas import NonBlank
from app.modules.zpj_contracts import Schema, ValidationError
from pydantic import Field, field_validator


class TaskInput(Schema):
    task_type: NonBlank
    count: int = Field(ge=0, strict=True)
    human_minutes: Positive
    ai_minutes: Positive | None
    handoff_percent: float | None = Field(ge=0, le=100, allow_inf_nan=False)
    review_minutes: NonNegative | None
    retry_error_rates: RetryRates = Field(default_factory=list)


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
    role_calendars: dict[NonBlank, RoleCalendar] | None = None
    ai_parallelism: int | None = Field(default=None, ge=1, le=1024, strict=True)
    arrival_weights: list[NonNegative] | None = Field(
        default=None, min_length=1, max_length=288
    )

    @field_validator("arrival_weights")
    @classmethod
    def valid_arrivals(cls, value):
        if value is not None and (not sum(value) > 0 or max(value) > 1e9):
            raise ValueError("到达权重需要正的总量，单段权重不能超过十亿")
        return value


def compile_inputs(data, model, plans, topic):
    """Bind assumptions to the actual plan versions. Never use SDK defaults for unknowns."""
    cfg = Scenario.model_validate(data)
    if (cfg.role_calendars or {}).keys() - model.get("capacities", {}).keys():
        raise ValidationError(message="排班引用了未确认的岗位")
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
        if not ai and (
            t.ai_minutes is not None or t.handoff_percent or t.retry_error_rates
        ):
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
                retry_error_rates=t.retry_error_rates,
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
            **cfg.model_dump(
                mode="json",
                include={"ai_parallelism", "arrival_weights", "role_calendars"},
                exclude_none=True,
            ),
        },
    )
