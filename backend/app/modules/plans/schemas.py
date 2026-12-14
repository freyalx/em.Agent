"""Wire models for plan drafts, immutable versions and exports."""

from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, Field, JsonValue, StringConstraints, model_validator

from ..zpj_contracts import Id, PageParams, Revision, Schema

NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
PlanStatus = Literal["draft", "frozen"]


class TaskAllocation(Schema):
    task_type: NonBlank
    handler_type: Literal["human", "ai", "hybrid"]
    role_id: str | None = None
    ai_share: float = Field(default=0.0, ge=0, le=1, allow_inf_nan=False)
    ai_model_version: str | None = None
    ai_unit_cost: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class ReviewRule(Schema):
    name: NonBlank
    trigger: NonBlank
    reviewer_role_id: NonBlank
    required: bool = True


class PlanConfig(Schema):
    task_allocations: list[TaskAllocation] = Field(default_factory=list)
    review_rules: list[ReviewRule] = Field(default_factory=list)
    role_capacities: dict[str, Annotated[int, Field(ge=0, strict=True)]] = Field(
        default_factory=dict
    )
    assumptions: list[str] = Field(default_factory=list)
    notes: dict[str, JsonValue] = Field(default_factory=dict)


class PlanListQuery(PageParams):
    model_version_id: Id | None = None
    series_id: Id | None = None
    status: PlanStatus | None = None


class PlanCreateRequest(Schema):
    model_version_id: Id | None = None
    previous_version_id: Id | None = None
    series_id: Id | None = None
    title: str | None = None
    config: PlanConfig | None = None
    change_note: str = ""


class PlanUpdateRequest(Schema):
    expected_revision: Revision
    title: NonBlank | None = None
    config: PlanConfig | None = None
    change_note: str | None = None

    @model_validator(mode="after")
    def require_edit(self) -> Self:
        if self.title is None and self.config is None and self.change_note is None:
            raise ValueError("请至少修改标题、配置或改动说明之一")
        return self


class PlanFreezeRequest(Schema):
    expected_revision: Revision | None = None
    change_note: str | None = None


class PlanSummary(Schema):
    id: Id
    project_id: Id
    model_version_id: Id
    series_id: Id
    previous_version_id: Id | None
    title: str
    status: PlanStatus
    version: int | None = Field(ge=1)
    revision: Revision
    change_note: str
    created_at: AwareDatetime
    saved_at: AwareDatetime


class PlanDetail(PlanSummary):
    config: PlanConfig


class PlanExportPayload(Schema):
    schema_version: Literal["1.0"] = "1.0"
    exported_at: AwareDatetime
    plan: PlanDetail
