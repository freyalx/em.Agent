"""Phase 0 boundaries. No dependency on the API, database or simulation runtime."""

from typing import Annotated, Generic, Literal, Protocol, TypeVar

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    model_validator,
)

Id = Annotated[str, Field(min_length=1)]
Revision = Annotated[int, Field(strict=True, ge=0)]
Item = TypeVar("Item")


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PageParams(Schema):
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)


class Page(Schema, Generic[Item]):
    items: list[Item]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)


class ErrorBody(Schema):
    code: str
    message: str
    detail: dict[str, JsonValue] | None

    @model_validator(mode="after")
    def check_revision(self) -> "ErrorBody":
        if self.code == "revision_conflict":
            revision = (self.detail or {}).get("current_revision")
            if type(revision) is not int or revision < 0:
                raise ValueError(
                    "revision_conflict requires a non-negative integer current_revision"
                )
        return self


class ContractError(Exception):
    status_code: int

    def __init__(self, code: str, message: str, detail: dict[str, JsonValue] | None = None):
        super().__init__(message)
        self.body = ErrorBody(code=code, message=message, detail=detail)


class UnauthorizedError(ContractError):
    status_code = 401

    def __init__(self):
        super().__init__("unauthorized", "请先登录")


class NotFoundError(ContractError):
    status_code = 404

    def __init__(self):
        super().__init__("not_found", "资源不存在")


class ConflictError(ContractError):
    status_code = 409

    def __init__(
        self,
        code: Literal[
            "revision_conflict", "model_unconfirmed", "plan_frozen", "plan_version_mismatch"
        ],
        message: str,
        *,
        current_revision: Revision | None = None,
    ):
        detail = None if current_revision is None else {"current_revision": current_revision}
        super().__init__(code, message, detail)


class ValidationError(ContractError):
    status_code = 422

    def __init__(
        self,
        code: str = "validation_error",
        message: str = "请求参数校验未通过",
        detail: dict[str, JsonValue] | None = None,
    ):
        super().__init__(code, message, detail)


# A. Request-scoped dependencies supplied by accounts, projects and modeling.
class CurrentUser(Schema):
    user_id: Id
    email: str
    nickname: str


class AuthContext(Protocol):
    @property
    def current_user(self) -> CurrentUser: ...

    def assert_project_owner(self, project_id: Id, user_id: Id) -> None: ...

    def list_owned_project_ids(self, user_id: Id) -> list[Id]: ...


class ConfirmedModel(Schema):
    id: Id
    project_id: Id
    version: int = Field(ge=1)
    status: Literal["confirmed"]
    roles: list[dict[str, JsonValue]]
    workflow: dict[str, JsonValue]
    rules: list[dict[str, JsonValue]]
    capacities: dict[str, JsonValue]


class ConfirmedModelReader(Protocol):
    def get_confirmed_model(self, project_id: Id, model_version_id: Id) -> ConfirmedModel: ...


# B. The caller owns the transaction and persists the receipt keyed by action_id.
class PlanTarget(Schema):
    type: Literal["plan"]
    id: Id
    revision: Revision


class ExperimentTarget(Schema):
    type: Literal["experiment"]
    id: Id


class AppliedAction(Schema, Generic[Item]):
    action_id: Id
    status: Literal["applied"]
    target: Item


PlanActionResult = AppliedAction[PlanTarget]
RetestActionResult = AppliedAction[ExperimentTarget]


class PlanActions(Protocol):
    def apply_plan_action(
        self,
        db: object,
        *,
        project_id: Id,
        user_id: Id,
        plan_id: Id,
        action_type: str,
        final_value: JsonValue,
        expected_revision: Revision,
        action_id: Id,
    ) -> PlanActionResult:
        """Update only the selected draft. Replay the original receipt on retry."""
        ...


class RetestActions(Protocol):
    def apply_retest_action(
        self,
        db: object,
        *,
        project_id: Id,
        user_id: Id,
        experiment_id: Id,
        final_value: JsonValue,
        action_id: Id,
    ) -> RetestActionResult:
        """On explicit confirmation, create one child experiment per action."""
        ...


# C. Report queries always use the authenticated user's project scope.
class ReportPath(Schema):
    id: Id


class ReportSummary(Schema):
    id: Id
    project_id: Id
    experiment_id: Id
    title: str
    created_at: AwareDatetime


class ReportDetail(ReportSummary):
    body: str
    run_ids: list[Id]


class ReportPage(Page[ReportSummary]):
    pass


class ReportReader(Protocol):
    def list_my_reports(self, user_id: Id, query: PageParams) -> ReportPage: ...

    def get_report(self, user_id: Id, report_id: Id) -> ReportDetail: ...
