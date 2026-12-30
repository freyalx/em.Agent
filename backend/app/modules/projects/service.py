import shutil
from heapq import nlargest
from pathlib import Path

from app.core.dependencies import revise
from app.modules.assistant.models import Action, Conversation, Message
from app.modules.experiments.models import Experiment, InputSnapshot, Run, RunMetric
from app.modules.modeling.models import EvidenceRef, ModelVersion
from app.modules.plans.models import PlanVersion
from app.modules.reports.models import Finding, Report
from app.modules.zpj_contracts import ContractError, NotFoundError, ValidationError
from sqlalchemy import delete, exists, select, update

from .models import Document
from .schemas import ProjectEdit, Topic


class ProjectBusyError(ContractError):
    status_code = 409

    def __init__(self, message: str):
        super().__init__("project_busy", message)


def delete_project(auth, project_id: str):
    project = auth.project(project_id, lock=True)
    db = auth.db
    # Posting a message locks its conversation, so wait for any in-flight insert.
    conv_ids = db.scalars(
        select(Conversation.id).filter_by(project_id=project_id).with_for_update()
    ).all()
    experiments = Experiment.project_id == project_id
    exp_ids = db.scalars(
        select(Experiment.id).where(experiments).with_for_update()
    ).all()
    runs = Run.experiment_id.in_(exp_ids)
    messages = Message.conversation_id.in_(conv_ids)
    active = ("queued", "running")
    busy = (
        exists().where(experiments, Experiment.status.in_(active))
        | exists().where(runs, Run.status.in_(active))
        | exists().where(messages, Message.status == "generating")
    )
    if db.scalar(select(busy)):
        raise ProjectBusyError(
            "该项目有正在运行的模拟或 AI 生成任务，请等待完成后再删除"
        )

    run_ids = db.scalars(select(Run.id).where(runs)).all()
    model_ids = db.scalars(
        select(ModelVersion.id).filter_by(project_id=project_id)
    ).all()
    doc_ids = db.scalars(select(Document.id).filter_by(project_id=project_id)).all()
    if conv_ids:
        msg_ids = db.scalars(select(Message.id).where(messages)).all()
        db.execute(delete(Action).where(Action.message_id.in_(msg_ids)))
        db.execute(delete(Message).where(messages))
        db.execute(delete(Conversation).where(Conversation.project_id == project_id))

    db.execute(
        delete(Finding).where(
            Finding.experiment_id.in_(exp_ids) | Finding.run_id.in_(run_ids)
        )
    )
    db.execute(delete(Report).where(Report.project_id == project_id))
    db.execute(delete(RunMetric).where(RunMetric.run_id.in_(run_ids)))
    db.execute(delete(Run).where(runs))
    # ck_experiment_retest requires both fields to become SQL NULL together.
    db.execute(
        update(Experiment)
        .where(experiments)
        .values(parent_experiment_id=None, single_change=None)
    )
    db.execute(delete(Experiment).where(experiments))
    db.execute(delete(InputSnapshot).where(InputSnapshot.project_id == project_id))

    plans = PlanVersion.project_id == project_id
    db.execute(update(PlanVersion).where(plans).values(previous_version_id=None))
    db.execute(delete(PlanVersion).where(plans))
    db.execute(
        delete(EvidenceRef).where(
            EvidenceRef.model_id.in_(model_ids) | EvidenceRef.document_id.in_(doc_ids)
        )
    )
    models = ModelVersion.project_id == project_id
    db.execute(update(ModelVersion).where(models).values(previous_version_id=None))
    db.execute(delete(ModelVersion).where(models))
    db.execute(delete(Document).where(Document.project_id == project_id))
    db.delete(project)


def clear_project_files(storage: Path, project_id: str):
    """Best-effort cleanup only after the database commit."""
    if (
        not project_id
        or project_id == "."
        or any(part in project_id for part in ("/", "\\", "..", "\0"))
    ):
        return
    for bucket in ("documents", "runs"):
        root = storage / bucket
        target = root / project_id
        try:
            if root.is_symlink() or target.is_symlink():
                continue
            if target.resolve().is_relative_to(root.resolve()):
                shutil.rmtree(target, ignore_errors=True)
        except (OSError, RuntimeError):
            # A missing, inaccessible or looping path must not undo a committed delete.
            continue


def edit_project(auth, project_id, expected, patch: ProjectEdit):
    project = auth.project(project_id, lock=True)
    changes = patch.model_dump(
        exclude_unset=True, exclude_none=True, exclude={"expected_revision"}
    )
    if changes.pop("clear_draft", False):
        if "draft" in changes:
            raise ValidationError(message="不能同时清空和修改课题")
        changes["draft"] = Topic().model_dump()
    if not changes:
        raise ValidationError(message="请提供要修改的内容")
    if "draft" in changes:
        changes["draft"] = Topic.model_validate(
            {**project.draft, **changes["draft"]}
        ).model_dump()
    return revise(auth.db, project, expected, **changes)


def owned_document(auth, document_id):
    doc = auth.db.get(Document, document_id)
    if doc is None:
        raise NotFoundError()
    auth.project(doc.project_id)
    return doc


def selected_fragments(db, project_id, document_ids, query, limit=12):
    """Retrieve only the selected files, keep original location with each excerpt."""
    if not document_ids:
        return []
    rows = db.scalars(
        select(Document).where(
            Document.project_id == project_id,
            Document.id.in_(document_ids),
            Document.removed.is_(False),
        )
    )
    docs = {d.id: d for d in rows}
    if set(docs) != set(document_ids):
        raise NotFoundError()
    terms = {query[i : i + 2] for i in range(min(len(query) - 1, 80))}
    result = []
    for key in dict.fromkeys(document_ids):
        doc = docs[key]
        if doc.status != "ready":
            raise ValidationError(message=f"请先补充《{doc.name}》的可读文字")

        def score(fragment):
            return sum(term in fragment["text"] for term in terms)

        # Search inside long pages as well, keeping the locator and verbatim quote.
        windows = (
            {"locator": part["locator"], "text": part["text"][offset : offset + 1000]}
            for part in doc.fragments
            for offset in range(0, max(1, len(part["text"]) - 100), 900)
        )
        for item in nlargest(max(1, limit // len(docs)), windows, key=score):
            result.append(
                {
                    "document_id": doc.id,
                    "name": doc.name,
                    "version": doc.version,
                    "locator": item["locator"],
                    "quote": item["text"][:1000],
                }
            )
    return result
