from typing import Literal

from app.algorithms.controls import difference
from app.modules.experiments.schemas import ComparisonQuery, RunEventsQuery
from app.modules.plans.schemas import NonBlank
from app.modules.zpj_contracts import Id, Revision, Schema
from pydantic import AwareDatetime, Field, JsonValue, computed_field

from .preparation import Scenario


class Chat(Schema):
    id: Id
    project_id: Id
    starters: dict[str, str] = Field(
        default_factory=lambda: {
            "1": "帮我整理课题，指出还缺哪些信息",
            "2": "哪些规则缺少依据或存在冲突？",
            "3": "请核对当前方案的分工和复核安排",
            "4": "与基线相比有哪些差异？请给出依据",
            "5": "根据记录提出一个原因假设和一项复验改动",
        }
    )


class Proposal(Schema):
    kind: Literal[
        "create_plan_bundle",
        "edit_topic",
        "edit_model",
        "prepare_inputs",
        "update_plan_title",
        "update_plan_change_note",
        "update_plan_config",
        "patch_plan_config",
        "retest",
    ]
    value: JsonValue
    reason: NonBlank


class Question(Schema):
    client_id: NonBlank = Field(max_length=128)
    text: NonBlank = Field(max_length=12000)
    step: int = Field(ge=1, le=5)
    model_id: Id | None = None
    plan_id: Id | None = None
    comparison_plan_ids: list[Id] = Field(default_factory=list, max_length=12)
    experiment_id: Id | None = None
    run_id: Id | None = None
    document_ids: list[Id] = Field(default_factory=list, max_length=12)
    request_plan_bundle: bool = False
    workload: Scenario | None = None
    auto_attach_documents: bool = True
    ui_state: dict[str, JsonValue] | None = None
    comparison: ComparisonQuery = ComparisonQuery()
    events: RunEventsQuery = RunEventsQuery(page_size=5)
    proposal: Proposal | None = None


class Accepted(Schema):
    reply_id: Id


class EditCard(Schema):
    edited_value: JsonValue = None
    skip: bool = False


class Apply(Schema):
    expected_revision: Revision | None = None
    confirm_start: bool = False


class Target(Schema):
    type: Literal["project", "model", "plan", "experiment", "snapshot", "plan_bundle"]
    id: Id
    revision: Revision | None = None
    plan_ids: list[Id] | None = None


class Receipt(Schema):
    action_id: Id
    status: Literal["applied"]
    target: Target


class Card(Schema):
    id: Id
    message_id: Id
    kind: str
    target_id: Id
    base_revision: int | None
    old_value: JsonValue
    proposed: JsonValue
    edited: JsonValue
    reason: str
    status: str
    receipt: dict | None

    @computed_field
    @property
    def changes(self) -> list[dict]:
        value = self.proposed if self.edited is None else self.edited
        if self.kind == "patch_plan_config":
            value = self.old_value | value
        return difference(self.old_value, value)


class MessageView(Schema):
    id: Id
    seq: int
    client_id: str
    role: str
    text: str
    status: str
    context: dict
    citations: list[dict]
    created_at: AwareDatetime
    actions: list[Card] = Field(default_factory=list)
