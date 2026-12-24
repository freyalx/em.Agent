"""Report bodies are generated once from persisted data, never on read."""

from collections import defaultdict
from datetime import timedelta
from typing import TypeVar

from sqlalchemy import func, select
from sqlalchemy.orm import Session, defer

from ..experiments.models import Experiment, Run, RunMetric
from ..experiments.replay import ReplayUnavailable, execution_info, iter_run_events
from ..experiments.schemas import ComparisonQuery, StaffingEstimate
from ..experiments.service import ExperimentService
from ..plans.models import PlanVersion, utcnow
from ..zpj_contracts import (
    AuthContext,
    ConflictError,
    Id,
    NotFoundError,
    Page,
    PageParams,
    ReportDetail,
    ReportPage,
    ReportReader,
    ReportSummary,
    ValidationError,
)
from .models import Finding, Report
from .schemas import (
    FindingCreateRequest,
    FindingDetail,
    FindingListQuery,
    ReportCreateRequest,
)

Reference = TypeVar("Reference", Run, Finding)


def _references(
    db: Session, exp: Experiment, model: type[Reference], ids: list[str]
) -> list[Reference]:
    if not ids:
        return []
    rows = db.scalars(
        select(model)
        .join(Experiment, model.experiment_id == Experiment.id)
        .where(Experiment.project_id == exp.project_id, model.id.in_(ids))
        .execution_options(populate_existing=True)
    )
    found = {row.id: row for row in rows}
    if len(found) != len(ids):
        raise NotFoundError()
    if any(row.experiment_id != exp.id for row in found.values()):
        raise ConflictError("plan_version_mismatch", "引用的运行或发现不属于当前实验")
    return [found[key] for key in ids]


def _verify_event(project_id: str, run: Run, payload: FindingCreateRequest) -> None:
    ref = payload.evidence_ref
    if not ref.event_id or run.status != "completed":
        return
    try:
        for event in iter_run_events(project_id, run):
            if event.event_id == ref.event_id:
                if any(
                    getattr(event, k) != getattr(ref, k)
                    for k in ("stage", "task_id", "seq")
                    if getattr(ref, k) is not None
                ):
                    raise ValidationError(
                        "invalid_evidence_ref", "证据定位字段与指定事件不符"
                    )
                return
    except ReplayUnavailable:
        # Some engines do not expose a standard business replay.
        return
    raise ValidationError("invalid_evidence_ref", "指定的事件编号在运行回放中不存在")


_METRIC_NAMES = {
    "response_time_minutes": "平均响应时长",
    "resolution_rate": "解决率",
    "human_operations": "人工操作量",
    "relative_human_load": "相对人工负荷",
    "operating_cost": "运营成本",
}


def _line(text: str) -> str:
    return " ".join(text.splitlines())


def _measurements(
    db: Session, project_id: str, runs: list[Run], budgets: dict[str, StaffingEstimate]
) -> list[str]:
    plans = {
        p.id: p
        for p in db.scalars(
            select(PlanVersion)
            .options(defer(PlanVersion.config))
            .where(
                PlanVersion.project_id == project_id,
                PlanVersion.id.in_([r.plan_version_id for r in runs]),
            )
        )
    }
    if any(r.plan_version_id not in plans for r in runs):
        raise NotFoundError()
    metrics = defaultdict(list)
    for metric in db.scalars(
        select(RunMetric)
        .where(
            RunMetric.run_id.in_([r.id for r in runs if r.status == "completed"]),
            RunMetric.time_bucket == "ALL",
            RunMetric.business_category == "ALL",
        )
        .order_by(RunMetric.metric_key)
    ):
        metrics[metric.run_id].append(metric)
    lines = [
        "## 运行数据（来自沙盘实测）",
        "",
        "以下为沙盘模拟结果，统计范围为全部时间和业务类别。",
    ]
    for run in runs:
        plan = plans[run.plan_version_id]
        lines.extend(
            [
                "",
                f"### {_line(plan.title)} V{plan.version}",
                "",
                f"运行 `{run.id}` · {run.status}",
            ]
        )
        proof = execution_info(project_id, run)
        if proof:
            source = (
                "演示数据"
                if proof.engine == "mock"
                else f"AgentSociety {proof.version} · {proof.steps} 步 · {proof.events} 条事件"
            )
            lines.append(f"执行来源 · {source}")
        if stats := budgets.get(run.id):
            unit = "元" if stats.currency == "CNY" else stats.currency
            cost = (
                "单价缺失"
                if stats.shift_budget is None
                else f"{stats.shift_budget:.2f} {unit}"
            )
            lines.append(
                f"排班试算 · {stats.people} 人 · {cost} · 班后处理 {stats.after_hours_minutes:.1f} 分钟"
            )
        if run.failure_reason:
            lines.append(f"- 失败原因：{_line(run.failure_reason)}")
        for failure in run.step_failures:
            lines.append(f"- 步骤异常：{_line(failure)}")
        if not metrics[run.id]:
            lines.append("- 暂无已完成的运行指标")
        for metric in metrics[run.id]:
            label = _METRIC_NAMES.get(metric.metric_key, metric.metric_key)
            value = (
                f"{metric.value:.6f}".rstrip("0").rstrip(".")
                if metric.value is not None
                else f"缺失（{metric.missing_reason}）"
            )
            lines.append(
                f"- {label}（{metric.metric_key}）：{value} {metric.unit}，样本数 {metric.sample_count}。{metric.calculation_basis}"
            )
    if budgets:
        lines.extend(["", "整班预算含来单时段内的排班工资和 AI 费用，未计班后工资。"])
    return lines


def _render(
    db: Session,
    project_id: str,
    payload: ReportCreateRequest,
    runs: list[Run],
    findings: list[Finding],
    budgets: dict[str, StaffingEstimate],
) -> str:
    sections = defaultdict(list)
    for finding in findings:
        refs = "，".join(
            f"{k}={_line(str(v))}"
            for k, v in finding.evidence_ref.items()
            if v is not None
        )
        sections[finding.kind].append(
            f"{_line(finding.content)}（运行 `{finding.run_id}`，{refs}）"
        )
    sections["assistant_explanation"].extend(map(_line, payload.assistant_explanations))
    sections["estimate"].extend(map(_line, payload.assistant_estimates))
    if payload.body is None:
        lines = [f"# {_line(payload.title)}", ""]
        if payload.summary_text:
            lines.extend([_line(payload.summary_text), ""])
        lines.extend(_measurements(db, project_id, runs, budgets))
    else:
        lines = [payload.body]
    for kind, heading in (
        ("observation", "复盘发现"),
        ("assistant_explanation", "助手原因解释（非实测数据）"),
        ("estimate", "助手预估（非实测数据）"),
    ):
        if payload.body is not None and not sections[kind]:
            continue
        lines.extend(["", f"## {heading}", ""])
        lines.extend(f"- {entry}" for entry in sections[kind] or ["暂无"])
    return "\n".join(lines)


class ReportService:
    def __init__(
        self,
        auth: AuthContext,
        experiments: ExperimentService | None = None,
        *,
        orchestrator="direct",
    ):
        self.orchestrator = orchestrator
        self.experiments = experiments
        self.auth = auth

    def _owned(self, db: Session, experiment_id: str) -> Experiment:
        user = self.auth.current_user
        exp = db.get(Experiment, experiment_id)
        if exp is None:
            raise NotFoundError()
        self.auth.assert_project_owner(exp.project_id, user.user_id)
        return exp

    def list_findings(
        self, db: Session, experiment_id: str, query: FindingListQuery
    ) -> Page[FindingDetail]:
        self._owned(db, experiment_id)
        filters = [Finding.experiment_id == experiment_id]
        if query.run_id:
            filters.append(Finding.run_id == query.run_id)
        if query.kind:
            filters.append(Finding.kind == query.kind)
        total = db.scalar(select(func.count()).select_from(Finding).where(*filters))
        rows = db.scalars(
            select(Finding)
            .where(*filters)
            .order_by(Finding.created_at.desc(), Finding.id.desc())
            .offset((query.page - 1) * query.page_size)
            .limit(query.page_size)
        )
        return Page[FindingDetail](
            items=[FindingDetail.model_validate(r, from_attributes=True) for r in rows],
            total=total,
            page=query.page,
            page_size=query.page_size,
        )

    def create_finding(
        self, db: Session, experiment_id: str, payload: FindingCreateRequest
    ) -> FindingDetail:
        exp = self._owned(db, experiment_id)
        (run,) = _references(db, exp, Run, [payload.run_id])
        _verify_event(exp.project_id, run, payload)
        finding = Finding(experiment_id=exp.id, **payload.model_dump(mode="json"))
        db.add(finding)
        db.flush()
        return FindingDetail.model_validate(finding, from_attributes=True)

    def create_report(
        self, db: Session, experiment_id: str, payload: ReportCreateRequest
    ) -> ReportDetail:
        exp = self._owned(db, experiment_id)
        runs = _references(db, exp, Run, payload.run_ids)
        findings = _references(db, exp, Finding, payload.finding_ids)
        budgets = {}
        if self.experiments and payload.body is None:
            comparison = self.experiments.get_comparison(db, exp.id, ComparisonQuery())
            budgets = {
                row.run_id: row.staffing
                for row in comparison.stage_distribution
                if row.staffing and row.run_id in payload.run_ids
            }
        body = _render(db, exp.project_id, payload, runs, findings, budgets)
        if self.experiments and payload.body is None:
            from ..experiments.insights import insights_for

            detail = self.experiments.get_experiment(db, exp.id)
            result = insights_for(
                db, self.experiments, detail, comparison, selected=set(payload.run_ids)
            )

            def number(x):
                return "缺少依据" if x is None else f"{x:.2f}"

            lines = ["", "## 关键发现摘要"]
            from ..experiments.review import review_before_advice

            checked = review_before_advice(db, self.experiments, detail, self.orchestrator)
            lines.extend(
                ["- " + _line(f["observation"]) for f in result["key_findings"]]
                or ["暂无可核对的差异。"]
            )
            lines.extend(
                [
                    "",
                    "## 成本三口径说明",
                    "运营成本按实际工时和 AI 调用计费。整班预算含 AI 调用费，不含班后加班费。释放工时不等于直接节省现金工资。",
                ]
            )
            for c in result["cost_perspectives"]:
                lines.append(
                    f"- {_line(c['plan_title'])} · 运营成本（{c['currency']}）{number(c['operating_cost'])} · 整班预算（{c['currency']}）{number(c['shift_budget'])} · 释放工时（小时）{number(c['released_hours'])}"
                )
            lines.extend(["", "## 按决策目标推荐方案"])
            lines.extend(
                [
                    f"- {m['goal']} · {_line(m['plan_title'])}，{m['reason']}。{m['pilot']}"
                    for m in result["decision_matrix"]
                ]
                or ["暂无完整指标。"]
            )
            if checked:
                if checked["status"] == "returned":
                    lines = [
                        "",
                        "## 独立复核未通过",
                        "已暂停自动推荐，请先核对以下问题。",
                    ]
                    lines.extend(
                        f"- {issue['stage']} {_line(issue['reason'])}"
                        for issue in checked["feedback"][:12]
                    )
                    if next_check := checked.get("recheck"):
                        lines.append(next_check["reason"])
                elif note := checked.get("calibration_note"):
                    lines = ["", "## 人工基线回测", note]
                else:
                    lines.extend(
                        [
                            "",
                            "## 独立复核",
                            "已核对来单、分流、异常接手、逐单复核和汇总指标。仅核验系统记录，用户自述仍需人工判断。",
                        ]
                    )
                    lines.extend(checked["limits"])
                    if checked.get("retest_result") and len(payload.run_ids)==len(detail.runs):
                        lines.extend(["","## 单因素复验",_line(checked["retest_result"])])
                    titles = {r.id:_line(r.plan_title) for r in detail.runs}
                    for brief in checked["briefs"]:
                        if not {brief["baseline"],brief["candidate"]}.issubset(payload.run_ids):
                            continue
                        lines.extend(["",f"## {titles[brief['candidate']]} 与参照 {titles[brief['baseline']]} 的试点判断", brief["reason"]])
                        seen = set()
                        for entry in (brief["primary"],brief["quality"],brief["budget"]):
                            if not entry or entry["metric"] in seen:
                                continue
                            seen.add(entry["metric"])
                            unit = {"minutes":"分钟","ops":"次","ratio":"%"}.get(entry["unit"], entry["unit"])
                            scale = 100 if unit=="%" else 1
                            lines.append(f"- {entry['label']}从 {entry['before']*scale:.2f} {unit} 到 {entry['after']*scale:.2f} {unit}。依据 " + "、".join(entry["evidence_ids"]))
                        lines.append(brief["stop_rule"])
                    for run in detail.runs:
                        if run.id in payload.run_ids:
                            count = sum(
                                1
                                for e in checked["evidence"].values()
                                if e["subject"] == run.id
                            )
                            lines.append(
                                f"- {_line(run.plan_title)} · {count} 项指标可复算，运行编号 {run.id}"
                            )
            else:
                lines.append("本轮使用测试引擎，结果仅供流程核对。")
            body += "\n" + "\n".join(lines)
        # Keep sequential saves ordered even if the host clock stalls or moves back.
        latest = db.scalar(
            select(func.max(Report.created_at)).where(Report.project_id == exp.project_id)
        )
        now = utcnow()
        report = Report(
            created_at=latest + timedelta(microseconds=1) if latest and latest >= now else now,
            project_id=exp.project_id,
            experiment_id=exp.id,
            title=payload.title,
            body=body,
            run_ids=list(payload.run_ids),
        )
        db.add(report)
        db.flush()
        return ReportDetail.model_validate(report, from_attributes=True)

    def list_my_reports(self, db: Session, query: PageParams) -> ReportPage:
        projects = self.auth.list_owned_project_ids(self.auth.current_user.user_id)
        visible = Report.project_id.in_(projects)
        total = db.scalar(select(func.count()).select_from(Report).where(visible))
        rows = db.scalars(
            select(Report)
            .options(defer(Report.body), defer(Report.run_ids))
            .where(visible)
            .order_by(Report.created_at.desc(), Report.id.desc())
            .offset((query.page - 1) * query.page_size)
            .limit(query.page_size)
        )
        return ReportPage(
            items=[
                ReportSummary.model_validate(row, from_attributes=True) for row in rows
            ],
            total=total,
            page=query.page,
            page_size=query.page_size,
        )

    def get_report(self, db: Session, report_id: str) -> ReportDetail:
        user = self.auth.current_user
        report = db.get(Report, report_id)
        if report is None:
            raise NotFoundError()
        self.auth.assert_project_owner(report.project_id, user.user_id)
        return ReportDetail.model_validate(report, from_attributes=True)

    def bind(self, db: Session) -> ReportReader:
        return _BoundReader(self, db)


class _BoundReader:
    """Session-bound seam C adapter for consumers using the original user_id protocol."""

    def __init__(self, service: ReportService, db: Session):
        self.service = service
        self.db = db

    def _verify_user(self, user_id: Id) -> None:
        if self.service.auth.current_user.user_id != user_id:
            raise NotFoundError()

    def list_my_reports(self, user_id: Id, query: PageParams) -> ReportPage:
        self._verify_user(user_id)
        return self.service.list_my_reports(self.db, query)

    def get_report(self, user_id: Id, report_id: Id) -> ReportDetail:
        self._verify_user(user_id)
        return self.service.get_report(self.db, report_id)
