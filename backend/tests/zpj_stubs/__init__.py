"""In-memory providers for the phase 0 contracts. Each test owns its session."""

from app.modules.zpj_contracts import (
    ConfirmedModel,
    ConflictError,
    CurrentUser,
    NotFoundError,
    UnauthorizedError,
)


class FakeAuthProvider:
    def __init__(self, user_id: str | None = None):
        self._users = {
            key: CurrentUser(user_id=key, email=f"{key}@example.test", nickname=f"用户{key}")
            for key in ("A", "B")
        }
        self._owners = {"project-a": "A", "project-b": "B"}
        self.switch_user(user_id)

    def switch_user(self, user_id: str | None) -> None:
        self._user = self._users[user_id] if user_id is not None else None

    @property
    def current_user(self) -> CurrentUser:
        if self._user is None:
            raise UnauthorizedError()
        return self._user.model_copy()

    def assert_project_owner(self, project_id: str, user_id: str) -> None:
        if self.current_user.user_id != user_id or self._owners.get(project_id) != user_id:
            raise NotFoundError()

    def list_owned_project_ids(self, user_id: str) -> list[str]:
        if self.current_user.user_id != user_id:
            raise NotFoundError()
        return [project for project, owner in self._owners.items() if owner == user_id]


class FakeConfirmedModelReader:
    """Call after checking ownership. IDs are scoped to the supplied project."""

    def __init__(self):
        self._models = {
            ("project-a", "refund-v1"): {
                "id": "refund-v1",
                "project_id": "project-a",
                "version": 1,
                "status": "confirmed",
                "roles": [{"id": "support", "name": "售后客服"}, {"id": "finance", "name": "财务"}],
                "workflow": {"name": "电商售后退款", "steps": ["受理", "审核", "退款"]},
                "rules": [
                    {"when": "审核通过", "then": "财务退款"},
                    {"task_type": "退款", "role_id": "support", "ai_allowed": True},
                ],
                "capacities": {"support": 2, "finance": 1},
            },
            ("project-a", "refund-draft"): {"status": "draft", "version": 2},
        }

    def get_confirmed_model(self, project_id: str, model_version_id: str) -> ConfirmedModel:
        key = (project_id, model_version_id)
        if key not in self._models:
            raise NotFoundError()
        model = self._models[key]
        if model["status"] != "confirmed":
            raise ConflictError("model_unconfirmed", "模型尚未确认")
        return ConfirmedModel.model_validate(model)
