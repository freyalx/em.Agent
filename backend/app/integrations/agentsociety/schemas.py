"""Engine-independent inputs, replay events and measurements."""

from typing import Annotated, Literal, Self

from app.modules.plans.schemas import NonBlank, PlanDetail
from app.modules.zpj_contracts import ConfirmedModel, Id, Schema
from pydantic import AwareDatetime, Field, JsonValue, model_validator

NonNegative = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Positive = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class UnitCosts(Schema):
    human_hourly_cost: NonNegative | None = None
    default_ai_unit_cost: NonNegative | None = None
    currency: NonBlank = "CNY"


class TaskWorkloadItem(Schema):
    task_type: NonBlank
    business_category: NonBlank
    count: int = Field(ge=0)
    base_human_minutes: Positive
    base_ai_minutes: Positive
    review_minutes: NonNegative = 5.0
    ai_error_rate: float = Field(default=0.1, ge=0, le=1)


class InputSnapshotData(Schema):
    seed: int = Field(ge=0)
    horizon_minutes: int = Field(default=480, gt=0)
    time_bucket_minutes: int = Field(default=60, gt=0)
    workloads: list[TaskWorkloadItem] = Field(default_factory=list)
    unit_costs: UnitCosts = Field(default_factory=UnitCosts)
    extra_conditions: dict[str, JsonValue] = Field(default_factory=dict)


class SimulationRunRequest(Schema):
    project_id: Id
    experiment_id: Id
    run_id: Id
    model: ConfirmedModel
    plan: PlanDetail
    snapshot: InputSnapshotData
    is_baseline: bool = False


class CompiledSimulationConfig(InputSnapshotData):
    schema_version: Literal["1.0"] = "1.0"
    project_id: Id
    experiment_id: Id
    run_id: Id
    model_version_id: Id
    plan_version_id: Id
    roles: dict[str, Annotated[int, Field(ge=0, strict=True)]]
    allocations: list[dict[str, JsonValue]]
    review_rules: list[dict[str, JsonValue]]


EngineRunStatus = Literal["queued", "running", "completed", "failed"]
ExperimentAggregateStatus = Literal["queued", "running", "completed", "failed", "partial_failed"]


class EngineSubmission(Schema):
    engine_run_id: Id
    run_id: Id
    run_dir: str
    adapter_name: str


class EngineStatusReport(Schema):
    engine_run_id: Id
    status: EngineRunStatus
    run_dir: str
    replay_path: str | None = None
    step_count: int = Field(default=0, ge=0)
    simulation_time: NonNegative | None = None
    failure_reason: str | None = None
    step_failures: list[str] = Field(default_factory=list)
    started_at: AwareDatetime | None = None
    finished_at: AwareDatetime | None = None


EventType = Literal[
    "task_created",
    "ai_processed",
    "human_processed",
    "review_queued",
    "review_completed",
    "rework_triggered",
    "handoff_to_human",
    "task_completed",
    "task_failed",
]


class BusinessEvent(Schema):
    event_id: Id
    seq: int = Field(ge=1)
    timestamp_minutes: NonNegative
    time_bucket: NonBlank
    task_id: Id
    task_type: str
    business_category: str
    stage: str
    event_type: EventType
    actor_type: Literal["system", "ai", "human"]
    actor_role_id: str | None = None
    wait_minutes: NonNegative = 0.0
    work_minutes: NonNegative = 0.0
    human_ops: int = Field(default=0, ge=0)
    ai_cost: NonNegative | None = None
    human_cost: NonNegative | None = None
    outcome: Literal["resolved", "rework", "escalated", "failed", "pending"] | None = None
    metadata: dict[str, JsonValue] = Field(default_factory=dict)


MetricKey = Literal[
    "response_time_minutes",
    "resolution_rate",
    "human_operations",
    "relative_human_load",
    "operating_cost",
]


class MetricRecord(Schema):
    metric_key: MetricKey
    time_bucket: str
    business_category: str
    value: float | None = Field(default=None, allow_inf_nan=False)
    unit: str
    sample_count: int = Field(ge=0)
    calculation_basis: str
    missing_reason: str | None = None

    @model_validator(mode="after")
    def check_missing(self) -> Self:
        if self.value is None and not (self.missing_reason or "").strip():
            raise ValueError("指标缺失时必须说明原因")
        if self.value is not None and self.missing_reason is not None:
            raise ValueError("已有指标值时不得附加缺失原因")
        return self
