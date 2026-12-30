"""Validate a portable projection of the workspace input without importing the app."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, NonNegativeInt, PositiveInt, model_validator

Amount = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Count = Annotated[int, Field(ge=0, strict=True)]


class Rule(BaseModel):
    task_type: str
    ai_allowed: bool


class Model(BaseModel):
    rules: list[Rule]
    capacities: dict[str, Count]


class Assignment(BaseModel):
    task_type: str
    handler_type: Literal["ai", "hybrid", "human"]
    ai_share: float = Field(ge=0, le=1)


class Review(BaseModel):
    required: bool
    reviewer_role_id: str


class Config(BaseModel):
    role_capacities: dict[str, Count]
    task_allocations: list[Assignment]
    review_rules: list[Review]


class Metric(BaseModel):
    metric_key: str
    value: Amount | None
    unit: str


class Events(BaseModel):
    arrivals: dict[str, PositiveInt] = Field(min_length=1)
    routed: dict[str, Count]
    manual: Count
    handoff: Count
    review: Count
    other: Count
    human_minutes: Amount
    human_cost: Amount | None
    ai_charge: Amount | None
    task_id: str | None = None

    @model_validator(mode="after")
    def counts(self) -> Self:
        if any(n > self.arrivals.get(k, -1) for k, n in self.routed.items()):
            raise ValueError("分流数与来单不符")
        return self


class Stage(BaseModel):
    stage: str
    total_wait_minutes: Amount
    longest_wait_task_id: str | None = None


class Staffing(BaseModel):
    shift_budget: Amount | None
    shift_payroll: Amount | None


class Run(BaseModel):
    run_id: str
    plan_version_id: str
    plan_title: str
    status: Literal["completed"]
    is_baseline: bool
    config: Config
    metrics: list[Metric]
    stages: list[Stage]
    events: Events | None
    staffing: Staffing | None
    note: str | None = None


class Comparison(BaseModel):
    model: Model
    runs: list[Run] = Field(min_length=1)
    seed: NonNegativeInt

    @model_validator(mode="after")
    def comparable(self) -> Self:
        if (
            len({r.run_id for r in self.runs}) != len(self.runs)
            or sum(r.is_baseline for r in self.runs) > 1
        ):
            raise ValueError("运行编号重复或存在多个基线")
        currencies = {
            m.unit
            for r in self.runs
            for m in r.metrics
            if m.metric_key == "operating_cost"
        }
        arrivals = [r.events.arrivals for r in self.runs if r.events]
        if len(currencies) > 1 or any(a != arrivals[0] for a in arrivals):
            raise ValueError("只能对比同币种、同批次的方案")
        return self
