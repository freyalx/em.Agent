from heapq import nlargest

from app.core.dependencies import revise
from app.modules.zpj_contracts import NotFoundError, ValidationError
from sqlalchemy import select

from .models import Document
from .schemas import ProjectEdit, Topic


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
