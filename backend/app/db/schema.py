"""One migration graph, preserving the independent schema used by the partner's tests."""

from app.modules.accounts import models as accounts
from app.modules.assistant import models as assistant
from app.modules.experiments import models as experiments
from app.modules.modeling import models as modeling
from app.modules.plans.models import PlansBase
from app.modules.projects import models as projects
from app.modules.reports import models as reports
from sqlalchemy import ForeignKeyConstraint, MetaData

from .base import Base

__all__ = [
    "accounts",
    "assistant",
    "experiments",
    "metadata",
    "modeling",
    "projects",
    "reports",
]
metadata = MetaData()
for source in (Base.metadata, PlansBase.metadata):
    for table in source.sorted_tables:
        copy = table.to_metadata(metadata)
        # SQLAlchemy's to_metadata drops dialect-specific conditions.
        if table.name == "reports":
            for constraint in copy.constraints:
                if constraint.name == "ck_reports_runs_pg":
                    constraint.ddl_if(dialect="postgresql")
                if constraint.name == "ck_reports_runs_sqlite":
                    constraint.ddl_if(dialect="sqlite")

for name in ("plan_versions", "input_snapshots", "experiments", "reports"):
    table = metadata.tables[name]
    table.append_constraint(
        ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="RESTRICT")
    )
    if "model_version_id" in table.c:
        table.append_constraint(
            ForeignKeyConstraint(
                ["project_id", "model_version_id"],
                ["model_versions.project_id", "model_versions.id"],
                ondelete="RESTRICT",
            )
        )
