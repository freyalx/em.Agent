from app.db.base import Base, Editable
from sqlalchemy import ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column


class ModelVersion(Editable, Base):
    __tablename__ = "model_versions"
    __table_args__ = (
        UniqueConstraint("project_id", "version"),
        UniqueConstraint("project_id", "id"),
    )
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    version: Mapped[int]
    status: Mapped[str] = mapped_column(default="draft")
    previous_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("model_versions.id")
    )
    content: Mapped[dict]


class EvidenceRef(Base):
    __tablename__ = "evidence_refs"
    model_id: Mapped[str] = mapped_column(ForeignKey("model_versions.id"), index=True)
    rule_id: Mapped[str]
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"))
    locator: Mapped[str]
    quote: Mapped[str]
