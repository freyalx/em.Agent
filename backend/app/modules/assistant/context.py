from app.algorithms.allocation import read_table, screen
from app.modules.experiments.insights import advisor_inputs
from app.modules.experiments.service import ExperimentService
from app.modules.modeling.profile import skill_terms
from app.modules.modeling.service import Reader, view
from app.modules.plans.service import PlanService
from app.modules.projects.models import Document
from app.modules.projects.service import selected_fragments
from app.modules.reports.models import Report
from app.modules.reports.schemas import FindingListQuery
from app.modules.reports.service import ReportService
from app.modules.zpj_contracts import NotFoundError, ValidationError
from sqlalchemy import func, select

from .models import Message


def selected_comparison(data, query):
    """Keep the assistant's totals and evidence in the same slice as the UI."""
    category = query.business_category
    bucket = query.time_bucket
    by_type = category not in (None, "ALL")
    by_time = bucket not in (None, "ALL")
    if by_type and category not in data["available_business_categories"]:
        raise ValidationError(message="当前对比没有这个任务类型，请重新选择")
    if by_time and bucket not in data["available_time_buckets"]:
        raise ValidationError(message="当前对比没有这个时段，请重新选择")
    if by_type or by_time:
        candidates = data["category_breakdown" if by_type else "trends"]
        sliced = {
            s["run_id"]: [
                m
                for m in s["metrics"]
                if m["business_category"] == (category or "ALL")
                and m["time_bucket"] == (bucket or "ALL")
            ]
            for s in candidates
        }
        for row in data["summary"]:
            row["metrics"] = sliced.get(row["run_id"], [])
        if by_type:
            data.pop("category_breakdown", None)
        if by_time:
            data.pop("trends", None)
    return data


def recent_reports(db, project_id, experiment_id):
    """Read metadata only, after project ownership and experiment membership checks."""
    query = (
        select(Report.id, Report.title, Report.created_at)
        .where(Report.project_id == project_id)
        .order_by(Report.created_at.desc(), Report.id.desc())
    )

    def summaries(condition, limit):
        return [
            {
                "id": row.id,
                "title": row.title,
                "created_at": row.created_at.isoformat(),
                "api_path": f"/api/v1/reports/{row.id}",
            }
            for row in db.execute(query.where(condition).limit(limit))
        ]

    return {
        "saved_reports": summaries(Report.experiment_id == experiment_id, 5),
        "project_reports": summaries(Report.experiment_id != experiment_id, 3),
    }


def collect(auth, conversation, q, orchestrator):
    db = auth.db
    pid = conversation.project_id
    project = auth.project(pid)
    from .team import CONFIRM, PREVIEW, prepare_review

    if q.text.strip() in (PREVIEW, CONFIRM):
        return prepare_review(ExperimentService(auth, Reader(auth)), db, project, q)
    reader = Reader(auth)
    plans = PlanService(auth, reader)
    experiments = ExperimentService(auth, reader)
    documents = select(Document).filter_by(
        project_id=pid, removed=False, status="ready"
    )
    if q.document_ids or not q.auto_attach_documents:
        documents = documents.where(Document.id.in_(q.document_ids))
    else:
        latest = (
            select(Document.name, func.max(Document.version).label("version"))
            .filter_by(project_id=pid, removed=False, status="ready")
            .group_by(Document.name)
            .subquery()
        )
        documents = documents.join(
            latest,
            (Document.name == latest.c.name) & (Document.version == latest.c.version),
        )
    docs = db.scalars(
        documents.order_by(Document.created_at.desc(), Document.id).limit(12)
    ).all()
    ids = q.document_ids or [d.id for d in docs]
    citations = selected_fragments(db, pid, ids, q.text)
    context = q.model_dump(mode="json", exclude={"text", "proposal", "client_id"})
    context["document_ids"] = ids
    context["project_revision"] = project.revision
    facts = {
        "topic": project.draft,
        "question": q.text,
        "page": q.step,
        "sources": citations,
        "ui_state": q.ui_state,
        "attached_documents": [
            {"name": d.name, "version": d.version, "status": d.status} for d in docs
        ],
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
    if q.comparison_plan_ids:
        if (
            q.step != 4
            or not model_id
            or q.experiment_id
            or len(set(q.comparison_plan_ids)) != len(q.comparison_plan_ids)
        ):
            raise ValidationError(message="请在新对比中选择同一模型的已定版方案")
        facts["candidates"] = {}
        for key in q.comparison_plan_ids:
            candidate = plans.get_plan(db, key)
            if candidate.project_id != pid or candidate.model_version_id != model_id:
                raise NotFoundError()
            if candidate.status != "frozen":
                raise ValidationError(message="请先定版所选方案")
            facts["candidates"][key] = candidate.config.model_dump(mode="json")
            citations.append(
                {
                    "plan_id": key,
                    "title": candidate.title,
                    "revision": candidate.revision,
                }
            )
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
        facts.update(recent_reports(db, pid, exp.id))
        if facts["saved_reports"]:
            context["latest_report_id"] = facts["saved_reports"][0]["id"]
        if exp.parent_experiment_id:
            facts["is_retest"] = True
            facts["single_change"] = exp.single_change
        model_id = exp.model_version_id
        comparison = experiments.get_comparison(db, exp.id, q.comparison)
        facts["comparison"] = selected_comparison(
            comparison.model_dump(mode="json"), q.comparison
        )
        if q.comparison.time_bucket in (None, "ALL"):
            facts["advisor_inputs"] = advisor_inputs(
                db, experiments, exp, comparison, q.comparison.business_category
            )
        facts["scope"] = q.comparison.model_dump(exclude_none=True)
        frozen = exp.snapshot.conditions.extra_conditions.get("topic")
        if isinstance(frozen, dict) and isinstance(frozen.get("question"), str):
            facts["topic"] = frozen
        if q.step == 5:
            facts["event_filter"] = q.events.model_dump(exclude_none=True)
        facts["run_sources"] = {
            r.id: r.execution.model_dump(mode="json") if r.execution else None
            for r in exp.runs
        }
        facts["conditions"] = exp.snapshot.conditions.model_dump(mode="json")
        if not q.proposal:
            from app.modules.experiments.review import review_before_advice

            checked = review_before_advice(db, experiments, exp)
            if checked and checked["status"] == "returned":
                facts["return_reason"] = checked["feedback"][0]["reason"] + checked.get(
                    "recheck", {}
                ).get("reason", "")
            elif checked and checked.get("calibration_note"):
                facts["calibration_note"] = checked["calibration_note"]
            elif (
                checked
                and exp.single_change
                and all(
                    x in ("ALL", None)
                    for x in (q.comparison.business_category, q.comparison.time_bucket)
                )
            ):
                facts["retest_result"] = checked.get("retest_result")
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
            facts["selected_run_id"] = q.run_id
            if not any(r.id == q.run_id for r in exp.runs):
                raise NotFoundError()
            filters = q.events.model_copy()
            for name, value in facts["scope"].items():
                if value != "ALL":
                    setattr(filters, name, value)
            events = experiments.list_run_events(db, q.run_id, filters)
            facts["event_total"] = events.total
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
    if q.request_plan_bundle or (
        q.step == 3
        and any(k in q.text for k in ("生成", "设计", "创建", "拟定"))
        and any(k in q.text.replace(" ", "") for k in ("多套", "三套", "3套"))
    ):
        if q.step != 3 or facts.get("model", {}).get("status") != "confirmed":
            raise ValidationError(message="请在方案共创页选择已确认的业务模型")
        facts["bundle_requested"] = True
    if q.workload and not (facts.get("bundle_requested") or facts.get("candidates")):
        raise ValidationError(message="请在设计方案或准备对比时补充业务量")
    if facts.get("bundle_requested") or facts.get("candidates"):
        content = facts["model"]["content"]
        try:
            scenario = (
                q.workload.model_dump(mode="json")
                if q.workload
                else read_table(
                    [
                        {"name": d.name, "version": d.version, "fragments": d.fragments}
                        for d in docs
                    ],
                    content["rules"],
                    project.draft.get("goals", [])
                    + project.draft.get("evaluation", [])
                    + [project.draft.get("question", "")],
                    columns=skill_terms("workload-quality"),
                    objectives=skill_terms("paired-trial"),
                )
            )
            if scenario:
                if facts.get("bundle_requested"):
                    if q.proposal or orchestrator != "openjiuwen":
                        facts["allocation"] = screen(content, scenario)
                else:
                    assigned = {
                        a["task_type"]
                        for plan in facts["candidates"].values()
                        for a in plan["task_allocations"]
                        if a["ai_share"] or a["handler_type"] == "ai"
                    }
                    for task in scenario["tasks"]:
                        if task["task_type"] not in assigned:
                            task.update(ai_minutes=None, handoff_percent=None)
                facts["scenario"] = scenario
                context["workload_basis"] = scenario["basis"]
                if not q.workload:
                    context["workload_documents"] = {
                        d.id: [d.name, d.version] for d in docs
                    }
        except ValueError as exc:
            raise ValidationError(message=str(exc)) from exc
    recent = db.scalars(
        select(Message)
        .filter_by(conversation_id=conversation.id, status="done")
        .order_by(Message.seq.desc())
        .limit(12)
    )
    history = []
    for m in recent:
        prior = m.context or {}
        if prior.get("comparison_plan_ids") and sorted(
            prior["comparison_plan_ids"]
        ) != sorted(q.comparison_plan_ids):
            continue
        if prior.get("experiment_id") and prior["experiment_id"] != q.experiment_id:
            continue
        if (
            q.experiment_id
            and prior.get("experiment_id") == q.experiment_id
            and prior.get("comparison") != context.get("comparison")
        ):
            continue
        history.append(
            {"role": m.role, "text": m.text[:3000], "page": prior.get("step")}
        )
    facts["history"] = history[::-1]
    return context, facts
