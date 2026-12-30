from typing import Literal, Self

from app.integrations.agentsociety.schemas import (
    EngineRunStatus,
    EventType,
    ExperimentAggregateStatus,
    InputSnapshotData,
    MetricRecord,
)
from pydantic import AwareDatetime, Field, JsonValue, model_validator

from ..plans.schemas import NonBlank
from ..zpj_contracts import Id, PageParams, Schema


class SnapshotCreateRequest(Schema):
    model_version_id: Id
    name: str = ""
    conditions: InputSnapshotData


class SnapshotDetail(SnapshotCreateRequest):
    id: Id
    project_id: Id
    seed: int
    created_at: AwareDatetime


class ExperimentCreateRequest(Schema):
    model_version_id: Id
    snapshot_id: Id
    plan_version_ids: list[Id] = Field(min_length=1)
    baseline_plan_version_id: Id | None = None
    title: str = ""

    @model_validator(mode="after")
    def validate_selection(self) -> Self:
        if len(set(self.plan_version_ids)) != len(self.plan_version_ids):
            raise ValueError("方案版本不得重复")
        if (
            self.baseline_plan_version_id is not None
            and self.baseline_plan_version_id not in self.plan_version_ids
        ):
            raise ValueError("基线必须是本次选中的方案版本")
        return self


class MyExperimentListQuery(PageParams):
    status: ExperimentAggregateStatus | None = None


class ExperimentListQuery(MyExperimentListQuery):
    model_version_id: Id | None = None


class ExecutionInfo(Schema):
    engine: Literal["mock", "agentsociety2"]
    reused_from_run_id: Id | None = None
    version: str | None = Field(
        default=None, pattern=r"^[0-9A-Za-z][0-9A-Za-z.+_-]{0,47}$"
    )
    steps: int | None = Field(default=None, gt=0, strict=True)
    events: int | None = Field(default=None, gt=0, strict=True)

    @model_validator(mode="after")
    def complete_receipt(self) -> Self:
        if self.engine == "agentsociety2" and not (
            self.version and self.steps and self.events
        ):
            raise ValueError("缺少运行回执")
        return self


class RunProgress(Schema):
    id: Id
    experiment_id: Id
    plan_version_id: Id
    plan_title: str
    plan_version: int
    is_baseline: bool
    status: EngineRunStatus
    engine_run_id: str | None
    execution: ExecutionInfo | None = None
    failure_reason: str | None
    step_failures: list[str]
    started_at: AwareDatetime | None
    finished_at: AwareDatetime | None


class ExperimentSummary(Schema):
    id: Id
    project_id: Id
    model_version_id: Id
    snapshot_id: Id
    baseline_plan_version_id: Id | None
    parent_experiment_id: Id | None
    title: str
    status: ExperimentAggregateStatus
    total_runs: int
    completed_runs: int
    failed_runs: int
    created_at: AwareDatetime
    finished_at: AwareDatetime | None


class ExperimentDetail(ExperimentSummary):
    single_change: dict[str, JsonValue] | None
    snapshot: SnapshotDetail
    runs: list[RunProgress]


class ComparisonQuery(Schema):
    time_bucket: str | None = None
    business_category: str | None = None


class StageWorkloadItem(Schema):
    stage: str
    event_count: int
    total_wait_minutes: float
    avg_wait_minutes: float
    total_work_minutes: float
    human_ops: int
    actor_roles: list[str]
    longest_wait_task_id: str | None = None
    longest_wait_minutes: float = 0


class _RunView(Schema):
    run_id: Id
    plan_version_id: Id
    plan_title: str
    status: EngineRunStatus


class RunTrendSeries(_RunView):
    metrics: list[MetricRecord]


class RunCategoryBreakdown(_RunView):
    metrics: list[MetricRecord]


class RunComparisonSummary(_RunView):
    plan_version: int
    is_baseline: bool
    failure_reason: str | None
    step_failures: list[str]
    metrics: list[MetricRecord]


class StaffingEstimate(Schema):
    people: int
    scheduled_minutes: int
    human_minutes: float
    after_hours_minutes: float
    shift_payroll: float | None
    ai_charge: float | None
    shift_budget: float | None
    currency: str


class RunStageDistribution(_RunView):
    staffing: StaffingEstimate | None = None
    stages: list[StageWorkloadItem]
    note: str | None = None


class ExperimentComparisonResponse(Schema):
    experiment_id: Id
    project_id: Id
    model_version_id: Id
    snapshot_id: Id
    status: ExperimentAggregateStatus
    baseline_plan_version_id: Id | None
    available_time_buckets: list[str]
    available_business_categories: list[str]
    summary: list[RunComparisonSummary]
    trends: list[RunTrendSeries]
    category_breakdown: list[RunCategoryBreakdown]
    stage_distribution: list[RunStageDistribution]


class RunEventsQuery(PageParams):
    task_id: Id | None = None
    stage: str | None = None
    event_type: EventType | None = None
    business_category: str | None = None
    time_bucket: str | None = None
    actor_role_id: str | None = None
    outcome: Literal["resolved", "rework", "escalated", "failed", "pending"] | None = (
        None
    )


class SingleChangeSpec(Schema):
    path: NonBlank = Field(
        pattern=(
            r"^(role_capacities\.[^.\s]+|"
            r"task_allocations\.(0|[1-9][0-9]*)\.(handler_type|role_id|ai_share|ai_model_version|ai_unit_cost)|"
            r"review_rules\.(0|[1-9][0-9]*)\.(trigger|reviewer_role_id|required))$"
        )
    )
    old_value: JsonValue
    new_value: JsonValue
    reason: str = ""

    @model_validator(mode="after")
    def require_change(self) -> Self:
        if self.old_value == self.new_value:
            raise ValueError("复验前后值必须不同")
        return self


class RetestCreateRequest(Schema):
    base_plan_version_id: Id
    single_change: SingleChangeSpec
    candidate_plan_version_id: Id | None = None
    keep_baseline: bool = True
    compare_with_source: bool = False
    title: str = ""
    plan_title: NonBlank | None = None
    change_note: str = ""

    @model_validator(mode="after")
    def title_for_derived_only(self) -> Self:
        if self.candidate_plan_version_id is not None and self.plan_title is not None:
            raise ValueError("仅自动派生方案可以指定新标题")
        return self
