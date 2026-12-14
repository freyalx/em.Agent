from typing import Literal, Self

from pydantic import AwareDatetime, Field, model_validator

from ..plans.schemas import NonBlank
from ..zpj_contracts import Id, PageParams, Schema

FindingKind = Literal["observation", "assistant_explanation", "estimate"]


class EvidenceRef(Schema):
    task_id: Id | None = None
    stage: NonBlank | None = None
    event_id: Id | None = None
    seq: int | None = Field(default=None, ge=1)
    replay_location: NonBlank | None = None
    note: str | None = None

    @model_validator(mode="after")
    def require_locator(self) -> Self:
        if not any((self.task_id, self.stage, self.event_id, self.replay_location)):
            raise ValueError("至少指定任务、环节、事件或回放位置之一")
        return self


class FindingCreateRequest(Schema):
    run_id: Id
    evidence_ref: EvidenceRef
    content: NonBlank
    kind: FindingKind = "observation"


class FindingListQuery(PageParams):
    run_id: Id | None = None
    kind: FindingKind | None = None


class FindingDetail(FindingCreateRequest):
    id: Id
    experiment_id: Id
    created_at: AwareDatetime


class ReportCreateRequest(Schema):
    title: NonBlank
    run_ids: list[Id] = Field(min_length=1)
    finding_ids: list[Id] = Field(default_factory=list)
    summary_text: str = ""
    assistant_explanations: list[NonBlank] = Field(default_factory=list)
    assistant_estimates: list[NonBlank] = Field(default_factory=list)
    body: str | None = None

    @model_validator(mode="after")
    def validate_references(self) -> Self:
        if len(self.run_ids) != len(set(self.run_ids)) or len(self.finding_ids) != len(
            set(self.finding_ids)
        ):
            raise ValueError("报告的运行或发现编号不得重复")
        if self.body is not None and not self.body.strip():
            raise ValueError("自定义报告正文不能为空")
        return self
