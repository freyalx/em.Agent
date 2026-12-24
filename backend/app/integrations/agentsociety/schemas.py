"""Engine-independent inputs, replay events and measurements."""

from typing import Annotated, Literal, Self

from app.modules.plans.schemas import NonBlank, PlanDetail
from app.modules.zpj_contracts import ConfirmedModel, Id, Schema
from pydantic import AwareDatetime, Field, JsonValue, model_validator

NonNegative = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Positive = Annotated[float, Field(gt=0, allow_inf_nan=False)]
RetryRates = Annotated[
    list[Annotated[float, Field(ge=0, le=1, strict=True)]],
    Field(max_length=2, strict=True),
]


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
    retry_error_rates: RetryRates = Field(default_factory=list)


Minute = Annotated[int, Field(ge=0, le=525600, strict=True)]


class RoleCalendar(Schema):
    """Service windows in minutes since the snapshot's start, including future shifts."""

    windows: list[tuple[Minute, Minute]] = Field(min_length=1, max_length=366)
    staffing: list[Annotated[int, Field(strict=True, ge=1)]] | None = None
    opening_load_minutes: NonNegative = 0

    @model_validator(mode="after")
    def chronological(self) -> Self:
        if self.staffing is not None and len(self.staffing) != len(self.windows):
            raise ValueError("各时段人数须与排班时段逐一对应")
        last = 0
        for start, end in self.windows:
            if start < last or end <= start:
                raise ValueError("岗位工作时段须按时间排列，不能重叠或为空")
            last = end
        return self


class InputSnapshotData(Schema):
    seed: int = Field(ge=0)
    horizon_minutes: int = Field(default=480, gt=0)
    time_bucket_minutes: int = Field(default=60, gt=0)
    workloads: list[TaskWorkloadItem] = Field(default_factory=list)
    unit_costs: UnitCosts = Field(default_factory=UnitCosts)
    extra_conditions: dict[str, JsonValue] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check_profile(self) -> Self:
        extra = self.extra_conditions
        if "intake_delay_minutes" in extra:
            lag = extra["intake_delay_minutes"]
            if (
                type(lag) not in (int, float)
                or not 0 <= lag <= 525600
                or "calibration" not in extra
            ):
                raise ValueError("共同等待仅限人工历史回测，须为一年内的非负分钟数")
        if "role_calendars" in extra:
            calendars = extra["role_calendars"]
            if not isinstance(calendars, dict):
                raise ValueError("排班请按岗位编号提供")
            for calendar in calendars.values():
                RoleCalendar.model_validate(calendar)
        if "ai_parallelism" in extra:
            n = extra["ai_parallelism"]
            if type(n) is not int or not 1 <= n <= 1024:
                raise ValueError("AI 并发数须为 1 至 1024 的整数")
        if "arrival_weights" in extra:
            weights = extra["arrival_weights"]
            if (
                not isinstance(weights, list)
                or not 1 <= len(weights) <= 288
                or any(
                    type(v) not in (int, float) or not 0 <= v <= 1e9 for v in weights
                )
                or not sum(weights) > 0
            ):
                raise ValueError("到达权重须为 1 至 288 段非负数且总和大于零")
        return self


class SimulationRunRequest(Schema):
    project_id: Id
    experiment_id: Id
    run_id: Id
    model: ConfirmedModel
    plan: PlanDetail
    snapshot: InputSnapshotData
    is_baseline: bool = False
    reuse_baseline: tuple[Id, Id] | None = None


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
ExperimentAggregateStatus = Literal[
    "queued", "running", "completed", "failed", "partial_failed"
]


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
    outcome: Literal["resolved", "rework", "escalated", "failed", "pending"] | None = (
        None
    )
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
