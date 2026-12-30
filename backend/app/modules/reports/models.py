"""Frozen reports and evidence-backed findings."""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Index, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..experiments.models import Experiment, Run
from ..plans.models import PlansBase, UTCDateTime, utcnow


def _id() -> str:
    return str(uuid4())


class Finding(PlansBase):
    __tablename__ = "findings"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('observation','assistant_explanation','estimate')", name="ck_finding_kind"
        ),
        Index("ix_findings_experiment_created", "experiment_id", "created_at", "id"),
    )

    id: Mapped[str] = mapped_column(primary_key=True, default=_id)
    experiment_id: Mapped[str] = mapped_column(
        ForeignKey(Experiment.id, ondelete="RESTRICT"), index=True
    )
    run_id: Mapped[str] = mapped_column(ForeignKey(Run.id, ondelete="RESTRICT"), index=True)
    evidence_ref: Mapped[dict] = mapped_column(JSON().with_variant(JSONB, "postgresql"))
    content: Mapped[str]
    kind: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Report(PlansBase):
    __tablename__ = "reports"
    __table_args__ = (
        Index("ix_reports_project_created", "project_id", "created_at", "id"),
        CheckConstraint("json_array_length(run_ids) > 0", name="ck_reports_runs_sqlite").ddl_if(
            dialect="sqlite"
        ),
        CheckConstraint("jsonb_array_length(run_ids) > 0", name="ck_reports_runs_pg").ddl_if(
            dialect="postgresql"
        ),
    )

    id: Mapped[str] = mapped_column(primary_key=True, default=_id)
    project_id: Mapped[str] = mapped_column(index=True)
    experiment_id: Mapped[str] = mapped_column(
        ForeignKey(Experiment.id, ondelete="RESTRICT"), index=True
    )
    title: Mapped[str]
    body: Mapped[str] = mapped_column(Text)
    run_ids: Mapped[list] = mapped_column(JSON().with_variant(JSONB, "postgresql"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
