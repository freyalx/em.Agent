from hashlib import sha256
from pathlib import Path
from typing import Annotated

from app.core.dependencies import DB, Auth, paginate
from app.db.base import new_id
from app.modules.zpj_contracts import NotFoundError, Page, PageParams, ValidationError
from fastapi import APIRouter, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, select

from .documents import FORMATS, MAX_BYTES, parse
from .models import Document, Project
from .schemas import DocumentView, NewProject, ProjectPatch, ProjectView
from .service import clear_project_files, delete_project, edit_project, owned_document

router = APIRouter(prefix="/api/v1", tags=["工作台与课题"])
Paging = Annotated[PageParams, Query()]


@router.get("/projects")
def projects(db: DB, auth: Auth, query: Paging) -> Page[ProjectView]:
    stmt = (
        select(Project)
        .filter_by(owner_id=auth.current_user.user_id)
        .order_by(Project.saved_at.desc(), Project.id)
    )
    return paginate(db, stmt, query, ProjectView)


@router.post("/projects", status_code=201)
def create_project(body: NewProject, db: DB, auth: Auth) -> ProjectView:
    row = Project(owner_id=auth.current_user.user_id, **body.model_dump())
    db.add(row)
    db.commit()
    return row


@router.get("/projects/{project_id}")
def project(project_id: str, auth: Auth) -> ProjectView:
    return auth.project(project_id)


@router.patch("/projects/{project_id}")
def save_project(
    project_id: str, body: ProjectPatch, auth: Auth, db: DB
) -> ProjectView:
    row = edit_project(auth, project_id, body.expected_revision, body)
    db.commit()
    return row


@router.delete("/projects/{project_id}", status_code=204)
def remove_project(project_id: str, auth: Auth, db: DB, request: Request):
    delete_project(auth, project_id)
    db.commit()
    clear_project_files(request.app.state.settings.storage, project_id)


@router.get("/projects/{project_id}/documents")
def documents(project_id: str, auth: Auth, db: DB, query: Paging) -> Page[DocumentView]:
    auth.project(project_id)
    stmt = (
        select(Document)
        .filter_by(project_id=project_id, removed=False)
        .order_by(Document.created_at.desc(), Document.id)
    )
    return paginate(db, stmt, query, DocumentView)


def file_path(request, doc):
    return request.app.state.settings.storage / "documents" / doc.project_id / doc.id


@router.post("/projects/{project_id}/documents", status_code=201)
def upload(
    project_id: str,
    auth: Auth,
    db: DB,
    request: Request,
    file: UploadFile,
    source: Annotated[str, Form(max_length=250)] = "用户上传",
) -> DocumentView:
    project = auth.project(project_id)
    name = Path(file.filename or "").name
    suffix = Path(name).suffix.lower()
    if suffix not in FORMATS or len(name) > 250 or any(ord(c) < 32 for c in name):
        raise ValidationError(
            message="请检查文件名与格式", detail={"allowed": sorted(FORMATS)}
        )
    doc = Document(id=new_id(), project_id=project.id, name=name, size=0, source=source)
    db.commit()
    path = file_path(request, doc)
    path.parent.mkdir(parents=True, exist_ok=True)
    checksum = sha256()
    try:
        with path.open("xb") as stream:
            while chunk := file.file.read(1024 * 1024):
                doc.size += len(chunk)
                if doc.size > MAX_BYTES:
                    raise ValidationError(message="单个文件不能超过 50 MB")
                stream.write(chunk)
                checksum.update(chunk)
        doc.sha256 = checksum.hexdigest()
        try:
            doc.fragments = parse(path, suffix)
            doc.status = "ready" if doc.fragments else "needs_text"
            if not doc.fragments:
                doc.error = "未提取到文字，请补充文字版"
        except ValidationError:
            raise
        except Exception:  # noqa: BLE001 -- third-party parsers raise format-specific exceptions
            doc.status = "failed"
            doc.error = "解析失败，请检查文件是否损坏、加密或使用了非 UTF-8 编码"
        auth.project(project_id, lock=True)
        doc.version = 1 + (
            db.scalar(
                select(func.max(Document.version)).filter_by(
                    project_id=project_id, name=name
                )
            )
            or 0
        )
        db.add(doc)
        db.commit()
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return doc


@router.get("/documents/{document_id}/content", response_class=FileResponse)
def content(document_id: str, request: Request, auth: Auth, preview: bool = False):
    doc = owned_document(auth, document_id)
    path = file_path(request, doc)
    if not path.is_file():
        raise NotFoundError()
    inline = preview and Path(doc.name).suffix.lower() in {
        ".pdf",
        ".txt",
        ".png",
        ".jpg",
        ".jpeg",
    }
    return FileResponse(
        path,
        filename=doc.name,
        content_disposition_type="inline" if inline else "attachment",
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/documents/{document_id}/fragments")
def fragments(document_id: str, auth: Auth, query: Paging) -> Page[dict[str, str]]:
    parts = owned_document(auth, document_id).fragments
    offset = (query.page - 1) * query.page_size
    return Page(
        items=parts[offset : offset + query.page_size],
        total=len(parts),
        **query.model_dump(),
    )


@router.delete("/documents/{document_id}", status_code=204)
def remove_document(document_id: str, db: DB, auth: Auth):
    doc = owned_document(auth, document_id)
    doc.removed = True
    db.commit()
