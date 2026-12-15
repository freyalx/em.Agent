from app.modules.experiments.service import ExperimentService
from app.modules.modeling.service import Reader, view
from app.modules.plans.service import PlanService
from app.modules.projects.service import selected_fragments
from app.modules.reports.schemas import FindingListQuery
from app.modules.reports.service import ReportService
from app.modules.zpj_contracts import NotFoundError, ValidationError
from sqlalchemy import select

from .models import Message


def collect(auth, conversation, q):
    db = auth.db
    pid = conversation.project_id
    project = auth.project(pid)
    reader = Reader(auth)
    plans = PlanService(auth, reader)
    experiments = ExperimentService(auth, reader)
    citations = selected_fragments(db, pid, q.document_ids, q.text)
    context = q.model_dump(mode="json", exclude={"text", "proposal", "client_id"})
    context["project_revision"] = project.revision
    facts = {
        "topic": project.draft,
        "question": q.text,
        "page": q.step,
        "sources": citations,
    }
    if (
        q.step != 3
        and q.plan_id
        or q.step < 4
        and (q.experiment_id or q.run_id)
        or q.run_id
        and not q.experiment_id
    ):
        raise ValidationError(message="请选择当前页面中的对象")
    model_id = q.model_id
    if q.plan_id:
        plan = plans.get_plan(db, q.plan_id)
        if plan.project_id != pid or model_id and plan.model_version_id != model_id:
            raise NotFoundError()
        model_id = plan.model_version_id
        facts["plan"] = plan.model_dump(mode="json")
        context["plan_revision"] = plan.revision
        citations.append(
            {"plan_id": plan.id, "revision": plan.revision, "title": plan.title}
        )
    if q.experiment_id:
        exp = experiments.get_experiment(db, q.experiment_id)
        if exp.project_id != pid or model_id and exp.model_version_id != model_id:
            raise NotFoundError()
        model_id = exp.model_version_id
        comparison = experiments.get_comparison(db, exp.id, q.comparison)
        facts["comparison"] = comparison.model_dump(mode="json")
        facts["conditions"] = exp.snapshot.conditions.model_dump(mode="json")
        facts["plans"] = {
            run.plan_version_id: plans.get_plan(
                db, run.plan_version_id
            ).config.model_dump(mode="json")
            for run in exp.runs
        }
        citations.append(
            {
                "experiment_id": exp.id,
                "snapshot_id": exp.snapshot_id,
                "status": exp.status,
            }
        )
        if q.run_id:
            if not any(r.id == q.run_id for r in exp.runs):
                raise NotFoundError()
            events = experiments.list_run_events(db, q.run_id, q.events)
            facts["events"] = [e.model_dump(mode="json") for e in events.items]
            citations.extend(
                {
                    "run_id": q.run_id,
                    "seq": e.seq,
                    "task_id": e.task_id,
                    "stage": e.stage,
                }
                for e in events.items
            )
        if q.step == 5:
            findings = ReportService(auth).list_findings(
                db, exp.id, FindingListQuery(run_id=q.run_id)
            )
            facts["findings"] = [f.model_dump(mode="json") for f in findings.items]
    if model_id:
        model = view(reader.load(model_id, pid))
        facts["model"] = model.model_dump(mode="json")
        context.update(model_id=model.id, model_revision=model.revision)
        citations.append(
            {"model_id": model.id, "version": model.version, "revision": model.revision}
        )
        citations.extend(ref.model_dump() for ref in model.content.evidence)
    recent = db.scalars(
        select(Message)
        .filter_by(conversation_id=conversation.id, status="done")
        .order_by(Message.seq.desc())
        .limit(12)
    )
    facts["history"] = [{"role": m.role, "text": m.text[:3000]} for m in recent][::-1]
    return context, facts
