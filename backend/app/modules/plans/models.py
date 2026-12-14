"""Plan storage, independent of the application's future shared metadata."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    TypeDecorator,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator[datetime]):
    """SQLite discards the offset. Store UTC and restore it on load."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("Expected an aware timestamp")
        return value.astimezone(UTC)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


class PlansBase(DeclarativeBase):
    pass


class PlanVersion(PlansBase):
    __tablename__ = "plan_versions"
    __table_args__ = (
        Index(
            "uq_plan_versions_series_frozen_version",
            "project_id",
            "series_id",
            "version",
            unique=True,
            sqlite_where=text("status = 'frozen'"),
            postgresql_where=text("status = 'frozen'"),
        ),
        CheckConstraint("revision >= 0", name="ck_plan_revision"),
        # SQL CHECK accepts UNKNOWN, so explicitly exclude frozen NULL versions.
        CheckConstraint(
            "(status = 'draft' AND version IS NULL) OR "
            "(status = 'frozen' AND version IS NOT NULL AND version >= 1)",
            name="ck_plan_status_version",
        ),
        Index("ix_plan_series_saved", "project_id", "series_id", "saved_at"),
        Index("ix_plan_model", "project_id", "model_version_id"),
    )

    id: Mapped[str] = mapped_column(primary_key=True, default=lambda: str(uuid4()))
    project_id: Mapped[str] = mapped_column(index=True)
    model_version_id: Mapped[str]
    series_id: Mapped[str]
    previous_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("plan_versions.id", ondelete="RESTRICT")
    )
    title: Mapped[str]
    config: Mapped[dict] = mapped_column(JSON().with_variant(JSONB, "postgresql"), default=dict)
    change_note: Mapped[str] = mapped_column(default="")
    status: Mapped[str] = mapped_column(default="draft")
    version: Mapped[int | None]
    revision: Mapped[int] = mapped_column(default=1)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    saved_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
