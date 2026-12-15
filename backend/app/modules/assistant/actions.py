from app.core.dependencies import reserve_write
from app.modules.experiments.schemas import RetestCreateRequest
from app.modules.experiments.service import ExperimentService, dispatch_experiment
from app.modules.modeling.schemas import ModelContent
from app.modules.modeling.service import Reader
from app.modules.plans.schemas import PlanConfig
from app.modules.plans.service import PlanService
from app.modules.projects.schemas import ProjectEdit, Topic
from app.modules.projects.service import edit_project
from app.modules.zpj_contracts import ConflictError, NotFoundError, ValidationError
from pydantic import ValidationError as Invalid
from sqlalchemy import select

from .models import Action, Conversation, Message

PLAN_FIELDS = {
    "update_plan_title": "title",
    "update_plan_change_note": "change_note",
    "update_plan_config": "config",
    "patch_plan_config": "config",
}


def validate(kind, value):
    try:
        if kind == "edit_topic":
            if not value:
                raise ValidationError(message="请填写课题改动")
            return Topic.model_validate(value).model_dump(exclude_unset=True)
        if kind == "edit_model":
            return ModelContent.model_validate(value).model_dump()
        if kind == "retest":
            return RetestCreateRequest.model_validate(value).model_dump()
        if kind in ("patch_plan_config", "update_plan_config"):
            return PlanConfig.model_validate(value).model_dump(
                exclude_unset=kind == "patch_plan_config"
            )
        if (
            kind in PLAN_FIELDS
            and isinstance(value, str)
            and (kind == "update_plan_change_note" or value.strip())
        ):
            return value
    except Invalid as exc:
        raise ValidationError(message="建议内容的字段或类型有误") from exc
    raise ValidationError(message="建议内容无效")


def make_action(pid, context, facts, proposal):
    step = facts["page"]
    kind = proposal.kind
    value = validate(kind, proposal.value)
    if step == 1 and kind == "edit_topic":
        target, rev, old = (
            pid,
            context["project_revision"],
            {k: facts["topic"].get(k) for k in value},
        )
    elif (
        step == 2
        and kind == "edit_model"
        and facts.get("model", {}).get("status") == "draft"
    ):
        target, rev, old = (
            context["model_id"],
            context["model_revision"],
            facts["model"]["content"],
        )
        prior = {r["id"]: r["manual_basis"] for r in old["rules"]}
        for rule in value["rules"]:
            if rule["manual_basis"] != prior.get(rule["id"], ""):
                raise ValidationError(message="人工依据请在业务建模页面核实")
    elif (
        step == 3
        and kind in PLAN_FIELDS
        and facts.get("plan", {}).get("status") == "draft"
    ):
        target, rev, old = (
            context["plan_id"],
            context["plan_revision"],
            facts["plan"][PLAN_FIELDS[kind]],
        )
    elif (
        step == 5
        and kind == "retest"
        and value["base_plan_version_id"] in facts.get("plans", {})
    ):
        target, rev, old = (
            context["experiment_id"],
            None,
            value["single_change"]["old_value"],
        )
    else:
        raise ValidationError(message="建议与当前步骤、所选目标或草稿状态不符")
    return Action(
        kind=kind,
        target_id=target,
        base_revision=rev,
        old_value=old,
        proposed=value,
        reason=proposal.reason,
    )


def owned_action(auth, key, lock=False):
    stmt = (
        select(Action, Conversation.project_id)
        .join(Message, Message.id == Action.message_id)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(Action.id == key, Conversation.user_id == auth.current_user.user_id)
    )
    if lock:
        reserve_write(auth.db)
        stmt = stmt.with_for_update(of=Action)
    row = auth.db.execute(stmt).first()
    if not row:
        raise NotFoundError()
    auth.project(row[1])
    return row


def require_pending(card):
    if card.status != "pending":
        raise ConflictError("action_closed", "这条建议已处理")


def apply_action(auth, key, body, worker):
    db = auth.db
    card, pid = owned_action(auth, key, lock=True)
    if card.receipt:
        return card.receipt
    require_pending(card)
    value = card.proposed if card.edited is None else card.edited
    if card.base_revision is not None and body.expected_revision != card.base_revision:
        raise ConflictError(
            "revision_conflict",
            "请按建议卡上的修订号确认",
            current_revision=card.base_revision,
        )
    reader = Reader(auth)
    target = card.target_id
    shared = {
        "project_id": pid,
        "user_id": auth.current_user.user_id,
        "action_id": key,
        "final_value": value,
    }
    if card.kind in PLAN_FIELDS:
        result = PlanService(auth, reader).apply_plan_action(
            db,
            plan_id=target,
            action_type=card.kind,
            expected_revision=card.base_revision,
            **shared,
        )
        receipt = result.model_dump(mode="json")
    elif card.kind == "retest":
        if not body.confirm_start:
            raise ValidationError(message="请明确确认启动复验")
        service = ExperimentService(auth, reader)
        result = service.apply_retest_action(db, experiment_id=target, **shared)
        receipt = result.model_dump(mode="json")
        child = result.target.id
        requests = service.build_run_requests(db, child)
    else:
        if card.kind == "edit_topic" and target == pid:
            row = edit_project(
                auth,
                pid,
                card.base_revision,
                ProjectEdit(draft=Topic.model_validate(value)),
            )
            kind = "project"
        elif card.kind == "edit_model":
            reader.load(target, pid)
            row = reader.update(
                target, card.base_revision, ModelContent.model_validate(value)
            )
            kind = "model"
        else:
            raise ValidationError(message="无效建议")
        receipt = {
            "action_id": key,
            "status": "applied",
            "target": {"type": kind, "id": target, "revision": row.revision},
        }
    card.status = "applied"
    card.receipt = receipt
    db.commit()
    if card.kind == "retest":
        dispatch_experiment(db, worker, child, requests)
    return receipt
