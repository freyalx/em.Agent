from app.db.base import Base, Editable
from sqlalchemy import ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column


class Project(Editable, Base):
    __tablename__ = "projects"
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str]
    draft: Mapped[dict] = mapped_column(default=dict)
    step: Mapped[int] = mapped_column(default=1)


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("project_id", "name", "version"),)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str]
    version: Mapped[int]
    size: Mapped[int]
    sha256: Mapped[str]
    source: Mapped[str]
    status: Mapped[str]
    error: Mapped[str | None]
    removed: Mapped[bool] = mapped_column(default=False)
    fragments: Mapped[list] = mapped_column(default=list)
