"""Experiment persistence shares metadata with the frozen plans it references."""

from datetime import datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import (
    JSON,
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..plans.models import PlansBase, UTCDateTime, utcnow


def _id() -> str:
    return str(uuid4())


_json = JSON().with_variant(JSONB, "postgresql")
# Paired retest fields need SQL NULL, not a JSON null literal.
_nullable_json = JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")


class InputSnapshot(PlansBase):
    __tablename__ = "input_snapshots"
    __table_args__ = (
        CheckConstraint("seed >= 0", name="ck_snapshot_seed"),
        Index("ix_snapshot_project_created", "project_id", "created_at"),
    )
    id: Mapped[str] = mapped_column(primary_key=True, default=_id)
    project_id: Mapped[str] = mapped_column(index=True)
    model_version_id: Mapped[str]
    name: Mapped[str] = mapped_column(default="")
    conditions: Mapped[dict] = mapped_column(_json)
    seed: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Experiment(PlansBase):
    __tablename__ = "experiments"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued','running','completed','failed','partial_failed')",
            name="ck_experiment_status",
        ),
        CheckConstraint(
            "(parent_experiment_id IS NULL AND single_change IS NULL) OR "
            "(parent_experiment_id IS NOT NULL AND single_change IS NOT NULL)",
            name="ck_experiment_retest",
        ),
        CheckConstraint(
            "parent_experiment_id IS NULL OR parent_experiment_id <> id",
            name="ck_experiment_parent",
        ),
        Index("ix_experiment_project_created", "project_id", "created_at", "id"),
        Index("ix_experiment_project_status", "project_id", "status"),
    )
    id: Mapped[str] = mapped_column(primary_key=True, default=_id)
    project_id: Mapped[str] = mapped_column(index=True)
    model_version_id: Mapped[str]
    snapshot_id: Mapped[str] = mapped_column(ForeignKey("input_snapshots.id", ondelete="RESTRICT"))
    baseline_plan_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("plan_versions.id", ondelete="RESTRICT")
    )
    title: Mapped[str] = mapped_column(default="")
    status: Mapped[str] = mapped_column(default="queued")
    parent_experiment_id: Mapped[str | None] = mapped_column(
        ForeignKey("experiments.id", ondelete="RESTRICT")
    )
    single_change: Mapped[dict | None] = mapped_column(_nullable_json)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class Run(PlansBase):
    __tablename__ = "runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued','running','completed','failed')", name="ck_run_status"
        ),
        UniqueConstraint("experiment_id", "plan_version_id", name="uq_runs_experiment_plan"),
    )
    id: Mapped[str] = mapped_column(primary_key=True, default=_id)
    experiment_id: Mapped[str] = mapped_column(
        ForeignKey("experiments.id", ondelete="RESTRICT"), index=True
    )
    plan_version_id: Mapped[str] = mapped_column(
        ForeignKey("plan_versions.id", ondelete="RESTRICT")
    )
    is_baseline: Mapped[bool] = mapped_column(default=False)
    status: Mapped[str] = mapped_column(default="queued")
    engine_run_id: Mapped[str | None]
    run_dir: Mapped[str | None]
    replay_path: Mapped[str | None]
    failure_reason: Mapped[str | None]
    step_failures: Mapped[list] = mapped_column(_json, default=list)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class RunMetric(PlansBase):
    __tablename__ = "run_metrics"
    __table_args__ = (
        UniqueConstraint(
            "run_id", "metric_key", "time_bucket", "business_category", name="uq_run_metrics_slice"
        ),
        CheckConstraint("sample_count >= 0", name="ck_metric_sample_count"),
        CheckConstraint(
            "(value IS NULL AND missing_reason IS NOT NULL AND length(trim(missing_reason)) > 0) OR "
            "(value IS NOT NULL AND missing_reason IS NULL)",
            name="ck_metric_missing_reason",
        ),
    )
    id: Mapped[str] = mapped_column(primary_key=True, default=_id)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="RESTRICT"), index=True)
    metric_key: Mapped[str]
    time_bucket: Mapped[str]
    business_category: Mapped[str]
    value: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    unit: Mapped[str]
    sample_count: Mapped[int]
    calculation_basis: Mapped[str]
    missing_reason: Mapped[str | None]
