from app.modules.plans.schemas import NonBlank
from app.modules.zpj_contracts import Revision, Schema
from pydantic import AwareDatetime, Field


class Topic(Schema):
    question: str = Field(default="", max_length=300)
    goals: list[NonBlank] = Field(default_factory=list)
    scenario: str = ""
    constraints: list[NonBlank] = Field(default_factory=list)
    evaluation: list[NonBlank] = Field(default_factory=list)


class NewProject(Schema):
    name: NonBlank = Field(max_length=160)
    draft: Topic = Topic()


class ProjectEdit(Schema):
    name: NonBlank | None = Field(default=None, max_length=160)
    draft: Topic | None = None
    step: int | None = Field(default=None, ge=1, le=5)


class ProjectPatch(ProjectEdit):
    expected_revision: Revision
    clear_draft: bool = False


class ProjectView(NewProject):
    id: str
    step: int
    revision: int
    created_at: AwareDatetime
    saved_at: AwareDatetime


class DocumentView(Schema):
    id: str
    project_id: str
    name: str
    version: int
    size: int
    source: str
    sha256: str
    status: str
    error: str | None
    created_at: AwareDatetime
