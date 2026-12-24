import json
import re
from pathlib import Path

from app.algorithms.policy import check_policy, extract_policy
from app.core.dependencies import reserve_write, revise
from app.integrations.llm.client import ModelUnavailable, complete
from app.integrations.llm.meter import measured, task_budget
from app.modules.projects.models import Document
from app.modules.zpj_contracts import (
    ConfirmedModel,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from pydantic import ValidationError as Invalid
from sqlalchemy import delete, select

from .models import EvidenceRef, ModelVersion
from .profile import policy_terms
from .schemas import Evidence, ModelContent, ModelView


def issues(body):
    errors = list(body.unresolved) + check_policy(body.model_dump(), policy_terms())
    roles = {r.id for r in body.roles}
    if not roles or len(roles) != len(body.roles):
        errors.append("请填写岗位并使用不同的岗位编号")
    if set(body.capacities) != roles:
        errors.append("容量和岗位编号要一一对应")
    steps = set(body.workflow.steps)
    if not steps or len(steps) != len(body.workflow.steps):
        errors.append("流程环节不能为空或重名")
    if any(e.source not in steps or e.target not in steps for e in body.workflow.edges):
        errors.append("流程连线的两端必须是现有环节")
    if not body.rules or len({r.id for r in body.rules}) != len(body.rules):
        errors.append("请填写任务规则并使用不同的规则编号")
    sources = {ref.rule_id for ref in body.evidence}
    for rule in body.rules:
        if rule.role_id not in roles or not body.capacities.get(rule.role_id):
            errors.append(f"{rule.task_type} 对应岗位不存在或容量为零")
        if rule.ai_reviewer_id and (
            not rule.ai_allowed
            or rule.ai_reviewer_id not in roles
            or not body.capacities.get(rule.ai_reviewer_id)
        ):
            errors.append(f"{rule.task_type} 的 AI 复核岗位或权限无效")
        if not rule.manual_basis.strip() and rule.id not in sources:
            errors.append(f"{rule.task_type} 缺少原文或人工确认依据")
    return errors


def view(row):
    result = ModelView.model_validate(row, from_attributes=True)
    result.issues = issues(result.content)
    return result


def _span(text, quote):
    """Map a whitespace-insensitive match back to one exact stored span."""
    if quote in text:
        return quote
    needle = "".join(quote.split())
    compact = "".join(text.split())
    start = compact.find(needle)
    if not needle or start < 0:
        return None
    indices = [i for i, char in enumerate(text) if not char.isspace()]
    return text[indices[start] : indices[start + len(needle) - 1] + 1]


def reconcile_evidence(db, project_id, body, allowed):
    # Restrict inference to the selected versions. Existing references are still
    # checked by check_sources, even if they came from an earlier conversation.
    docs = db.scalars(
        select(Document)
        .filter_by(project_id=project_id, status="ready", removed=False)
        .where(Document.id.in_(allowed))
        .order_by(Document.created_at.desc(), Document.id)
    ).all()
    fragments = {d.id: d.fragments for d in docs}
    for ref in body.evidence:
        parts = fragments.get(ref.document_id, [])
        for part in sorted(parts, key=lambda p: p["locator"] != ref.locator):
            if quote := _span(part["text"], ref.quote):
                ref.quote, ref.locator = quote, part["locator"]
                break

    covered = {e.rule_id for e in body.evidence}
    for rule in body.rules:
        if rule.id in covered:
            continue
        candidates = []
        for doc in docs:
            for part in doc.fragments:
                text = part["text"]
                if not _span(text, rule.task_type):
                    continue
                # A volume row or a list of task names alone cannot prove policy.
                terms = set(
                    re.findall(
                        r"人工|禁止|复核|负责|接手|核对|允许|必须|不得|处理|审核|AI",
                        text.replace(rule.task_type, ""),
                    )
                )
                if not terms - {"处理", "AI", "审核"}:
                    continue
                if rule.ai_allowed and re.search(r"(禁止|不得)\s*(使用)?\s*AI", text):
                    continue
                if not rule.ai_allowed and re.search(r"允许\s*(使用)?\s*AI", text):
                    continue
                score = len(terms) + sum(t in rule.description for t in terms)
                candidates.append((score, doc.id, part))
        if candidates:
            _, doc_id, part = max(candidates, key=lambda c: c[0])
            body.evidence.append(
                Evidence(
                    rule_id=rule.id,
                    document_id=doc_id,
                    locator=part["locator"],
                    quote=part["text"],
                )
            )
    return body


def check_sources(db, project_id, body, allowed=None):
    rules = {r.id for r in body.rules}
    for e in body.evidence:
        doc = db.get(Document, e.document_id)
        if (
            not doc
            or doc.project_id != project_id
            or (allowed is not None and doc.id not in allowed)
        ):
            raise NotFoundError()
        if e.rule_id not in rules or not any(
            p["locator"] == e.locator and e.quote in p["text"] for p in doc.fragments
        ):
            raise ValidationError(
                message="引用与规则、原文位置或内容不一致",
                detail={"rule_id": e.rule_id},
            )


def extract(settings, draft, db, project_id, document_ids, budget=None):
    budget = budget or task_budget()
    prompt = """依据课题和资料提取现行流程，输出符合 schema 的 JSON 对象。summary 简要概括流程。
只按实际来单类型各生成一条规则，task_type 与业务量表中的任务名称逐字一致。处理、复核、返工是环节，不另算来单。
如果规定某类任务经 AI 处理后必须复核，ai_reviewer_id 填复核岗位 id，否则为 null。主责 role_id 填接手该任务的人工岗位。
不把 AI 或系统当成人员岗位。summary 最多80字，岗位和规则描述力求简洁。
每个岗位用唯一 id，description 写职责，capacities 以岗位 id 为键、并行人数为值。
区分现行任务和 AI 能否参与，禁止 AI 时 human_only=true 且 ai_allowed=false。
workflow.steps 按资料中的业务分流、各岗位处理、异常转交和结果汇合绘制，节点用简短中文，禁止把不同任务画成串行。没有依据的环节不要添加。workflow.steps 是环节名称数组，连线端点必须用相同名称。每个任务规则用唯一 id，
evidence 按 rule_id 逐条关联，原文连续逐字引用，保留 document_id 和 locator。
不得填写 manual_basis。只将阻碍确认模型的关键缺口列入 unresolved，假设列入 assumptions。"""

    if settings.orchestrator == "openjiuwen" and settings.provider != "offline":
        from openjiuwen.harness.skills.mount import split_skill_front_matter

        path = (
            Path(__file__).resolve().parents[4]
            / "ecosystem_assets"
            / "policy-reader"
            / "SKILL.md"
        )
        _, instructions = split_skill_front_matter(path.read_text(encoding="utf8"))
        prompt += "\n" + instructions

    def prepare(data):
        from app.modules.projects.service import selected_fragments

        fragments = selected_fragments(
            db, project_id, data["document_ids"], data["topic"].get("question", "")
        )
        db.commit()
        if not fragments:
            raise ModelUnavailable()
        return {
            "schema": ModelContent.model_json_schema(),
            "topic": data["topic"],
            "sources": fragments,
        }

    def generate(data):
        try:
            with measured(budget, settings, "业务建模专家", "extract"):
                return {"text": "".join(complete(settings, prompt, data))}
        except ModelUnavailable:
            if settings.provider != "offline":
                raise
            try:
                return {
                    "text": json.dumps(
                        extract_policy(data["sources"], policy_terms()),
                        ensure_ascii=False,
                    )
                }
            except ValueError as exc:
                raise ModelUnavailable(str(exc)) from exc

    def verify(data):
        body = ModelContent.model_validate_json(data["text"])
        for rule in body.rules:
            rule.manual_basis = ""
        reconcile_evidence(db, project_id, body, document_ids)
        check_sources(db, project_id, body, document_ids)
        return {"model": body.model_dump(mode="json"), "issues": issues(body)}

    payload = {"document_ids": document_ids, "topic": draft}
    try:
        if settings.orchestrator == "openjiuwen":
            from app.integrations.jiuwen import run_workflow

            result = run_workflow(
                "business_model_flow",
                [
                    ("prepare", "资料预处理与片段检索", prepare, "tool"),
                    (
                        "extract",
                        "提取岗位与业务流程",
                        generate,
                        "tool" if settings.provider == "offline" else "llm",
                    ),
                    ("verify", "原文证据锚定与规则冲突校验", verify, "verifier"),
                ],
                payload=payload,
            )
        else:
            result = verify(generate(prepare(payload)))
    except (Invalid, TypeError, RuntimeError) as exc:
        raise ModelUnavailable() from exc
    return ModelContent.model_validate(result["model"])


class Reader:
    def __init__(self, auth):
        self.auth = auth
        self.db = auth.db

    def load(self, key, project_id=None, lock=False):
        stmt = select(ModelVersion).filter_by(id=key)
        if lock:
            reserve_write(self.db)
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        row = self.db.scalar(stmt)
        if not row or (project_id and row.project_id != project_id):
            raise NotFoundError()
        self.auth.project(row.project_id)
        return row

    def get_confirmed_model(self, project_id, model_version_id):
        row = self.load(model_version_id, project_id)
        if row.status != "confirmed":
            raise ConflictError("model_unconfirmed", "请先确认业务模型")
        return ConfirmedModel(
            id=row.id,
            project_id=row.project_id,
            version=row.version,
            status=row.status,
            **{k: row.content[k] for k in ("roles", "workflow", "rules", "capacities")},
        )

    def save(self, row, body):
        check_sources(self.db, row.project_id, body)
        self.db.execute(delete(EvidenceRef).filter_by(model_id=row.id))
        self.db.add_all(
            [EvidenceRef(model_id=row.id, **e.model_dump()) for e in body.evidence]
        )

    def update(self, key, expected, body=None):
        row = self.load(key, lock=True)
        if row.status != "draft":
            raise ConflictError("model_frozen", "已确认的模型只读，请另存新版")
        if body is None:
            body = ModelContent.model_validate(row.content)
            if problems := issues(body):
                raise ValidationError(
                    message="请先解决模型问题", detail={"issues": problems}
                )
            changes = {"status": "confirmed"}
        else:
            changes = {"content": body.model_dump()}
        revise(self.db, row, expected, **changes)
        self.save(row, body)
        return row
