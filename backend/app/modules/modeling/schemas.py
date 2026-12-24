from typing import Annotated

from app.modules.plans.schemas import NonBlank
from app.modules.zpj_contracts import Id, Revision, Schema
from pydantic import AwareDatetime, Field


class Role(Schema):
    id: NonBlank
    name: NonBlank
    description: str = ""


class Edge(Schema):
    source: NonBlank
    target: NonBlank
    condition: str = ""


class Workflow(Schema):
    steps: list[NonBlank] = Field(default_factory=list)
    edges: list[Edge] = Field(default_factory=list)


class Rule(Schema):
    id: NonBlank
    task_type: NonBlank
    description: NonBlank
    role_id: NonBlank
    human_only: bool = False
    ai_allowed: bool
    ai_reviewer_id: NonBlank | None = None
    manual_basis: str = ""


class Evidence(Schema):
    rule_id: NonBlank
    document_id: Id
    locator: NonBlank
    quote: NonBlank


class ModelContent(Schema):
    summary: str = Field(default="", max_length=600)
    roles: list[Role] = Field(default_factory=list)
    capacities: dict[str, Annotated[int, Field(ge=0, strict=True)]] = Field(
        default_factory=dict
    )
    workflow: Workflow = Workflow()
    rules: list[Rule] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    assumptions: list[NonBlank] = Field(default_factory=list)
    unresolved: list[NonBlank] = Field(default_factory=list)


class ModelCreate(Schema):
    content: ModelContent | None = None
    previous_version_id: Id | None = None
    extract: bool = False
    document_ids: list[Id] = Field(default_factory=list, max_length=12)


class Expected(Schema):
    expected_revision: Revision


class ModelUpdate(Expected):
    content: ModelContent


class ModelView(Schema):
    id: Id
    project_id: Id
    version: int
    status: str
    previous_version_id: str | None
    content: ModelContent
    revision: int
    created_at: AwareDatetime
    saved_at: AwareDatetime
    issues: list[str] = Field(default_factory=list)
    budget: dict | None = None
