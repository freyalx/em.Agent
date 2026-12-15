from hashlib import sha256
from typing import Annotated

from app.modules.accounts.models import LoginSession, User
from app.modules.plans.models import utcnow
from app.modules.projects.models import Project
from app.modules.zpj_contracts import (
    ConflictError,
    CurrentUser,
    NotFoundError,
    Page,
    PageParams,
    UnauthorizedError,
)
from fastapi import Depends, Request
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

COOKIE = "em_session"


def get_db(request: Request):
    with request.app.state.sessions() as session:
        yield session


DB = Annotated[Session, Depends(get_db)]


def reserve_write(db: Session):
    """SQLite ignores FOR UPDATE. Reserve the write before reading an editable row."""
    if db.get_bind().dialect.name == "sqlite":
        conn = db.connection()
        if not conn.connection.driver_connection.in_transaction:
            conn.exec_driver_sql("BEGIN IMMEDIATE")


def digest(token: str):
    return sha256(token.encode()).hexdigest()


class Account:
    def __init__(self, db, user):
        self.db = db
        self.current_user = CurrentUser(
            user_id=user.id, email=user.email, nickname=user.nickname
        )

    def assert_project_owner(self, project_id, user_id):
        if user_id != self.current_user.user_id or not self.db.scalar(
            select(Project.id).filter_by(id=project_id, owner_id=user_id)
        ):
            raise NotFoundError()

    def list_owned_project_ids(self, user_id):
        if user_id != self.current_user.user_id:
            raise NotFoundError()
        return list(self.db.scalars(select(Project.id).filter_by(owner_id=user_id)))

    def project(self, project_id: str, *, lock=False):
        stmt = select(Project).filter_by(
            id=project_id, owner_id=self.current_user.user_id
        )
        if lock:
            reserve_write(self.db)
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        row = self.db.scalar(stmt)
        if not row:
            raise NotFoundError()
        return row


def get_auth(request: Request, db: DB):
    token = request.cookies.get(COOKIE)
    if not token:
        raise UnauthorizedError()
    user = db.scalar(
        select(User)
        .join(LoginSession)
        .where(LoginSession.digest == digest(token), LoginSession.expires_at > utcnow())
    )
    if not user:
        raise UnauthorizedError()
    return Account(db, user)


Auth = Annotated[Account, Depends(get_auth)]


def paginate(db, stmt, query: PageParams, output):
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    rows = db.scalars(
        stmt.offset((query.page - 1) * query.page_size).limit(query.page_size)
    )
    return Page[output](
        items=[output.model_validate(x, from_attributes=True) for x in rows],
        total=total,
        **query.model_dump(),
    )


def revise(db, row, expected, **values):
    cls = type(row)
    changed = db.execute(
        update(cls)
        .where(cls.id == row.id, cls.revision == expected)
        .values(**values, revision=cls.revision + 1)
        .execution_options(synchronize_session=False)
    )
    db.refresh(row)
    if changed.rowcount != 1:
        raise ConflictError(
            "revision_conflict", "内容已更新，请重新核对", current_revision=row.revision
        )
    return row
