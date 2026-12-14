"""Plan business operations. The caller owns the transaction in every entry point."""

from copy import deepcopy
from typing import cast
from uuid import uuid4

from pydantic import JsonValue
from pydantic import ValidationError as SchemaError
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, defer

from ..zpj_contracts import (
    AuthContext,
    ConfirmedModel,
    ConfirmedModelReader,
    ConflictError,
    Id,
    NotFoundError,
    Page,
    PlanActionResult,
    PlanTarget,
    Revision,
    ValidationError,
)
from .models import PlanVersion, utcnow
from .schemas import (
    PlanConfig,
    PlanCreateRequest,
    PlanDetail,
    PlanExportPayload,
    PlanFreezeRequest,
    PlanListQuery,
    PlanSummary,
    PlanUpdateRequest,
)


def _freeze_issues(config: PlanConfig, model: ConfirmedModel) -> list[str]:
    issues = []
    roles = {role["id"] for role in model.roles if isinstance(role.get("id"), str)}
    capacities = model.capacities | config.role_capacities
    human_only = {
        rule["task_type"]
        for rule in model.rules
        if isinstance(rule.get("task_type"), str)
        and (rule.get("ai_allowed") is False or rule.get("human_only") is True)
    }

    def check_role(path: str, role_id: str, required: bool) -> None:
        capacity = capacities.get(role_id, 0)
        if role_id not in roles:
            issues.append(f"{path}：岗位 {role_id} 不存在")
        elif required and (type(capacity) not in (int, float) or capacity <= 0):
            issues.append(f"{path}：岗位 {role_id} 无可用容量")

    if not config.task_allocations:
        issues.append("task_allocations：至少需要一条任务分工")
    for i, task in enumerate(config.task_allocations):
        path = f"task_allocations[{i}]"
        needs_human = task.handler_type in ("human", "hybrid")
        if task.role_id:
            check_role(f"{path}.role_id", task.role_id, needs_human)
        elif needs_human:
            issues.append(f"{path}.role_id：人工或混合处理必须指定岗位")
        if task.handler_type == "ai" and task.ai_share <= 0:
            issues.append(f"{path}.ai_share：AI 处理占比必须大于 0")
        if task.handler_type == "human" and task.ai_share > 0:
            issues.append(f"{path}.ai_share：纯人工处理的 AI 占比必须为 0")
        if task.task_type in human_only and (task.handler_type != "human" or task.ai_share > 0):
            issues.append(f"{path}：{task.task_type} 仅允许人工处理")
    for i, rule in enumerate(config.review_rules):
        check_role(f"review_rules[{i}].reviewer_role_id", rule.reviewer_role_id, rule.required)
    for role_id in config.role_capacities:
        check_role("role_capacities", role_id, False)
    return issues


def _load(db: Session, plan_id: str, project_id: str | None = None) -> PlanVersion:
    stmt = select(PlanVersion).where(PlanVersion.id == plan_id)
    if project_id is not None:
        stmt = stmt.where(PlanVersion.project_id == project_id)
    # A failed conditional update must see the latest committed revision, even
    # when an older instance is still in this session's identity map.
    row = db.scalar(stmt.execution_options(populate_existing=True))
    if row is None:
        raise NotFoundError()
    return row


def _check_draft(plan: PlanVersion, expected_revision: int | None) -> None:
    if plan.status == "frozen":
        raise ConflictError("plan_frozen", "已定版方案为只读，请另存新草稿")
    if expected_revision is not None and expected_revision != plan.revision:
        raise ConflictError(
            "revision_conflict",
            "方案已被其他操作更新，请重新核对",
            current_revision=plan.revision,
        )


def _write_draft(
    db: Session,
    project_id: str,
    plan_id: str,
    expected_revision: int,
    changes: dict,
) -> PlanVersion:
    stmt = (
        update(PlanVersion)
        .where(
            PlanVersion.id == plan_id,
            PlanVersion.project_id == project_id,
            PlanVersion.status == "draft",
            PlanVersion.revision == expected_revision,
        )
        .values(**changes, revision=PlanVersion.revision + 1, saved_at=utcnow())
        .returning(PlanVersion)
        .execution_options(synchronize_session=False, populate_existing=True)
    )
    updated = db.scalar(stmt)
    if updated is None:
        current = _load(db, plan_id, project_id)
        _check_draft(current, expected_revision)
        raise RuntimeError("Draft update unexpectedly matched no rows")
    db.flush()
    return updated


class PlanService:
    def __init__(self, auth: AuthContext, model_reader: ConfirmedModelReader):
        self.auth = auth
        self.model_reader = model_reader

    def _owned_plan(self, db: Session, plan_id: str) -> PlanVersion:
        user = self.auth.current_user
        plan = _load(db, plan_id)
        self.auth.assert_project_owner(plan.project_id, user.user_id)
        return plan

    def list_plans(self, db: Session, project_id: str, query: PlanListQuery) -> Page[PlanSummary]:
        self.auth.assert_project_owner(project_id, self.auth.current_user.user_id)
        filters = [PlanVersion.project_id == project_id]
        if query.model_version_id is not None:
            filters.append(PlanVersion.model_version_id == query.model_version_id)
        if query.series_id is not None:
            filters.append(PlanVersion.series_id == query.series_id)
        if query.status is not None:
            filters.append(PlanVersion.status == query.status)
        total = db.scalar(select(func.count()).select_from(PlanVersion).where(*filters))
        rows = db.scalars(
            select(PlanVersion)
            .options(defer(PlanVersion.config))
            .where(*filters)
            .order_by(PlanVersion.saved_at.desc(), PlanVersion.id.desc())
            .offset((query.page - 1) * query.page_size)
            .limit(query.page_size)
            .execution_options(populate_existing=True)
        )
        return Page[PlanSummary](
            items=[PlanSummary.model_validate(row, from_attributes=True) for row in rows],
            total=total,
            page=query.page,
            page_size=query.page_size,
        )

    def create_plan(self, db: Session, project_id: str, payload: PlanCreateRequest) -> PlanDetail:
        self.auth.assert_project_owner(project_id, self.auth.current_user.user_id)
        model_id, series_id, title = payload.model_version_id, payload.series_id, payload.title
        config = payload.config.model_dump(mode="json") if payload.config else None
        if payload.previous_version_id is not None:
            source = _load(db, payload.previous_version_id, project_id)
            if series_id not in (None, source.series_id) or model_id not in (
                None,
                source.model_version_id,
            ):
                raise ConflictError("plan_version_mismatch", "原方案的系列或模型版本不匹配")
            model_id, series_id = source.model_version_id, source.series_id
            if title is None:
                title = source.title
            if config is None:
                config = deepcopy(source.config)
        if not model_id or not title or not title.strip():
            raise ValidationError(message="请提供模型版本及非空方案标题")
        self.model_reader.get_confirmed_model(project_id, model_id)
        plan = PlanVersion(
            project_id=project_id,
            model_version_id=model_id,
            series_id=series_id or str(uuid4()),
            previous_version_id=payload.previous_version_id,
            title=title.strip(),
            config=config if config is not None else PlanConfig().model_dump(mode="json"),
            change_note=payload.change_note,
        )
        db.add(plan)
        db.flush()
        return PlanDetail.model_validate(plan, from_attributes=True)

    def get_plan(self, db: Session, plan_id: str) -> PlanDetail:
        return PlanDetail.model_validate(self._owned_plan(db, plan_id), from_attributes=True)

    def _update_draft_in_tx(
        self,
        db: Session,
        *,
        project_id: str,
        plan_id: str,
        expected_revision: int,
        title: str | None = None,
        config: PlanConfig | None = None,
        change_note: str | None = None,
    ) -> PlanVersion:
        changes = {}
        if title is not None:
            changes["title"] = title
        if config is not None:
            changes["config"] = config.model_dump(mode="json")
        if change_note is not None:
            changes["change_note"] = change_note
        return _write_draft(db, project_id, plan_id, expected_revision, changes)

    def update_plan(self, db: Session, plan_id: str, payload: PlanUpdateRequest) -> PlanDetail:
        plan = self._owned_plan(db, plan_id)
        updated = self._update_draft_in_tx(
            db,
            project_id=plan.project_id,
            plan_id=plan_id,
            expected_revision=payload.expected_revision,
            title=payload.title,
            config=payload.config,
            change_note=payload.change_note,
        )
        return PlanDetail.model_validate(updated, from_attributes=True)

    def freeze_plan(
        self,
        db: Session,
        plan_id: str,
        payload: PlanFreezeRequest | None = None,
    ) -> PlanDetail:
        plan = self._owned_plan(db, plan_id)
        payload = payload or PlanFreezeRequest()
        _check_draft(plan, payload.expected_revision)
        revision = plan.revision
        model = self.model_reader.get_confirmed_model(plan.project_id, plan.model_version_id)
        issues = _freeze_issues(PlanConfig.model_validate(plan.config), model)
        if issues:
            raise ValidationError(
                "plan_validation_failed", "方案校验未通过，无法定版", {"issues": issues}
            )

        # Serialize competing drafts in one series until the caller commits.
        # SQLite serializes writers; MAX and UPDATE share a single statement.
        if db.get_bind().dialect.name == "postgresql":
            db.execute(
                select(
                    func.pg_advisory_xact_lock(
                        func.hashtext(plan.project_id), func.hashtext(plan.series_id)
                    )
                )
            )
        next_version = (
            select(func.coalesce(func.max(PlanVersion.version), 0) + 1)
            .where(
                PlanVersion.project_id == plan.project_id,
                PlanVersion.series_id == plan.series_id,
                PlanVersion.status == "frozen",
            )
            .correlate(None)
            .scalar_subquery()
        )
        changes = {"status": "frozen", "version": next_version}
        if payload.change_note is not None:
            changes["change_note"] = payload.change_note
        frozen = _write_draft(db, plan.project_id, plan_id, revision, changes)
        return PlanDetail.model_validate(frozen, from_attributes=True)

    def export_plan(self, db: Session, plan_id: str) -> PlanExportPayload:
        return PlanExportPayload(exported_at=utcnow(), plan=self.get_plan(db, plan_id))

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
        """The assistant locks the card and replays any persisted receipt before calling."""
        if self.auth.current_user.user_id != user_id:
            raise NotFoundError()
        self.auth.assert_project_owner(project_id, user_id)
        session = cast(Session, db)
        plan = _load(session, plan_id, project_id)
        _check_draft(plan, expected_revision)
        fields = {
            "update_plan_title": "title",
            "update_plan_change_note": "change_note",
            "update_plan_config": "config",
            "patch_plan_config": "config",
        }
        if not isinstance(action_type, str) or action_type not in fields or final_value is None:
            raise ValidationError(message="不支持的方案动作或缺少最终值")
        if action_type == "patch_plan_config":
            if not isinstance(final_value, dict):
                raise ValidationError(message="方案配置补丁必须为对象")
            final_value = plan.config | final_value
        try:
            edit = PlanUpdateRequest.model_validate(
                {
                    "expected_revision": expected_revision,
                    fields[action_type]: final_value,
                }
            )
        except SchemaError as exc:
            raise ValidationError(message="建议卡最终值不符合方案格式") from exc
        updated = self._update_draft_in_tx(
            session,
            project_id=project_id,
            plan_id=plan_id,
            expected_revision=edit.expected_revision,
            title=edit.title,
            config=edit.config,
            change_note=edit.change_note,
        )
        return PlanActionResult(
            action_id=action_id,
            status="applied",
            target=PlanTarget(type="plan", id=updated.id, revision=updated.revision),
        )
