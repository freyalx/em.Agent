"""Read-only review of frozen business inputs, raw events, and aggregate claims."""

from collections import OrderedDict
from math import isclose
from threading import Lock

from app.algorithms.assurance import audit_run, historical_deviation, verify_claim
from app.algorithms.checkpoints import Replay, digest, plan_replay
from app.algorithms.decision import design_trial, pilot_brief
from app.modules.modeling.profile import policy_terms
from app.modules.modeling.schemas import ModelContent
from app.modules.modeling.service import Reader, check_sources, issues
from app.modules.plans.models import PlanVersion
from app.modules.zpj_contracts import ContractError
from sqlalchemy import select

from ecosystem_assets import check_plan

from .calibration import assess
from .models import Run
from .replay import ReplayUnavailable, iter_run_events
from .schemas import ComparisonQuery

_CACHE = OrderedDict()
_LOCK = Lock()
METRICS = {
    "response_time_minutes": "minutes",
    "resolution_rate": "ratio",
    "relative_human_load": "ratio",
    "human_operations": "ops",
}


def check_metrics(comparison, runs, currency):
    bank, problems = {}, []
    baseline = next((r.run_id for r in comparison.summary if r.is_baseline), None)
    denominator = runs.get(baseline, {}).get("human_minutes")
    for row in comparison.summary:
        run = row.run_id
        if run not in runs:
            problems.append(f"{run} 缺少可复算的运行记录")
            continue
        data = runs[run] | {
            "relative_human_load": runs[run]["human_minutes"] / denominator
            if denominator
            else None
        }
        expected = METRICS | {"operating_cost": currency}
        if sorted(m.metric_key for m in row.metrics) != sorted(expected):
            problems.append(f"{run} 指标重复或缺失")
        for m in row.metrics:
            if m.metric_key not in expected:
                continue
            value = data[m.metric_key]
            if (
                m.unit != expected[m.metric_key]
                or m.time_bucket != "ALL"
                or m.business_category != "ALL"
                or (value is None) != (m.value is None)
                or value is not None
                and not isclose(value, m.value, rel_tol=1e-6, abs_tol=1e-6)
            ):
                problems.append(f"{run} 的 {m.metric_key} 与逐单复算不符")
            elif value is not None:
                bank[run + "/" + m.metric_key] = {
                    "subject": run,
                    "metric": m.metric_key,
                    "scope": "ALL/ALL",
                    "unit": m.unit,
                    "value": value,
                }
        # These come from the event replay, independently of the engine's totals.
        for metric, unit in (
            ("wait_minutes", "minutes"),
            ("review_wait_minutes", "minutes"),
            ("shift_budget", currency),
            ("human_minutes", "minutes"),
        ):
            if data.get(metric) is not None:
                bank[run + "/" + metric] = {
                    "subject": run,
                    "metric": metric,
                    "scope": "ALL/ALL",
                    "unit": unit,
                    "value": data[metric],
                }
    return {"evidence": bank, "problems": problems, "baseline": baseline}


def write_report(data, mode):
    claims = []
    bank = data["evidence"]
    base = data["baseline"]
    for key, item in bank.items():
        ref = str(base) + "/" + item["metric"]
        if item["subject"] == base or ref not in bank:
            continue
        value, prior = item["value"], bank[ref]["value"]
        claim = dict(
            **item,
            evidence_id=key,
            reference_id=ref,
            reference_subject=base,
            direction="higher"
            if value > prior
            else "lower"
            if value < prior
            else "equal",
        )
        if mode == "full" or value != prior:
            claims.append(claim)
    return claims


def review_before_advice(db, service, exp, orchestrator="direct"):
    """Gate all automated advice on the same full experiment, even for filtered views."""
    if "calibration" not in exp.snapshot.conditions.extra_conditions and all(
        r.execution and r.execution.engine == "mock" for r in exp.runs
    ):
        return None
    return review_experiment(db, service, exp, orchestrator, "full")


def review_experiment(db, service, exp, orchestrator, mode):
    project, model_id = exp.project_id, exp.model_version_id
    reader = Reader(service.auth)
    row = reader.load(model_id, project)
    model = ModelContent.model_validate(row.content)
    body = model.model_dump(mode="json")
    snapshot = exp.snapshot.conditions.model_dump(mode="json")
    comparison = service.get_comparison(db, exp.id, ComparisonQuery())
    configs = dict(
        db.execute(
            select(PlanVersion.id, PlanVersion.config).where(
                PlanVersion.project_id == project,
                PlanVersion.model_version_id == model_id,
                PlanVersion.status == "frozen",
                PlanVersion.id.in_([r.plan_version_id for r in exp.runs]),
            )
        ).all()
    )
    raw = snapshot["extra_conditions"]
    priorities = raw.get("priorities")
    objective = (
        priorities[0]
        if isinstance(priorities, list)
        and priorities
        and isinstance(priorities[0], str)
        else "response_time_minutes"
    )
    scope = digest([project, exp.id, model_id])
    with _LOCK:
        # Entries contain only aggregate results, examples of failed IDs and hashes.
        cache = dict(_CACHE.get(scope, {}))
    replay = Replay(scope, cache)
    feedback = []
    history = []
    checks = {}

    def reject(stage, message):
        owner = {
            "C0": "决策负责人",
            "C1": "业务建模专家",
            "C2": "业务建模专家",
            "C3": "方案推演专家",
            "C4": "方案推演专家",
            "C5": "分析写作专家",
            "C6": "分析写作专家",
        }
        feedback.append({"stage": stage, "reason": message, "owner": owner[stage]})

    def start(_):
        replay.run(
            "C0",
            "1",
            [body["evidence"], snapshot["extra_conditions"], exp.snapshot_id],
            [],
            lambda: {"documents": len({e.document_id for e in model.evidence})},
        )
        checks["design"] = design_trial(
            [
                {
                    "plan": r.plan_version_id,
                    "model": exp.model_version_id,
                    "input": exp.snapshot_id,
                    "seed": exp.snapshot.seed,
                    "scope": "ALL/ALL",
                }
                for r in exp.runs
            ],
            exp.baseline_plan_version_id,
            objective,
            exp.total_runs,
        )
        for issue in checks["design"]["issues"]:
            reject("C0", issue)
        if exp.snapshot.model_version_id != model_id or exp.status != "completed":
            reject("C0", "实验未完成或输入版本不一致")
        return {"summary": "已锁定本项目的模型、方案及业务输入"}

    def policy(_):
        try:
            check_sources(db, project, model)
        except ContractError:
            reject("C1", "引用与项目原文不一致，请重新定位")
        replay.run(
            "C1",
            "policy-" + digest(policy_terms()),
            body["rules"],
            ["C0"],
            lambda: {"rules": len(model.rules)},
        )
        for problem in replay.run("C2", "1", body, ["C1"], lambda: issues(model)):
            reject("C2", problem)
        return {"summary": "已核对制度出处、人工确认、权限和责任岗位"}

    def simulation(_):
        guards = replay.run(
            "C3",
            "1",
            configs,
            ["C2"],
            lambda: {k: check_plan(body, v) for k, v in configs.items()},
        )
        logs = {}
        for run in exp.runs:
            if run.plan_version_id not in guards:
                reject("C3", "无法取得同项目定版方案")
                continue
            for problem in guards[run.plan_version_id]["issues"]:
                reject("C3", run.plan_title + " " + problem)
            if not run.execution or run.execution.engine != "agentsociety2":
                reject("C4", run.plan_title + " 缺少真实 SDK 执行回执")
            try:
                logs[run.id] = [
                    e.model_dump(mode="json")
                    for e in iter_run_events(project, db.get(Run, run.id))
                ]
                if (
                    run.execution
                    and run.execution.events
                    and run.execution.events != len(logs[run.id])
                ):
                    reject("C4", "回执事件数与原始记录不一致")
            except ReplayUnavailable as exc:
                reject("C4", str(exc))

        def audit():
            results = {}
            for run in exp.runs:
                if run.id not in logs:
                    continue
                data = audit_run(
                    logs[run.id], body, configs[run.plan_version_id], snapshot
                )
                arrivals = data.pop("arrivals")
                data["arrival_key"] = digest(arrivals)
                data["event_digest"] = digest(logs[run.id])
                data["plan_version_id"] = run.plan_version_id
                results[run.id] = data
            return results

        checks["runs"] = replay.run(
            "C4",
            "1",
            [snapshot, logs, [(r.id, r.plan_version_id) for r in exp.runs]],
            ["C3"],
            audit,
        )
        if len({r["arrival_key"] for r in checks["runs"].values()}) > 1:
            reject("C4", "各方案来单、任务类型或到达时刻不同")
        for key, data in checks["runs"].items():
            for reason in data["issues"]:
                reject("C4", key + " " + reason)
        return {"summary": "已检查方案分流、异常接手和逐单复核，无额外模拟"}

    def analyze(_):
        data = replay.run(
            "C5",
            "1",
            [r.model_dump(mode="json") for r in comparison.summary],
            ["C4"],
            lambda: check_metrics(
                comparison, checks["runs"], snapshot["unit_costs"]["currency"]
            ),
        )
        for issue in data["problems"]:
            reject("C5", issue)
        checks["evidence"] = data["evidence"]
        checks["claims"] = replay.run(
            "C6", "1", mode, ["C5"], lambda: write_report(data, mode)
        )
        checks["limits"] = ["仅描述该批输入下的结果，需结合实际业务校准。"]
        checks["history"] = historical_deviation(
            snapshot["extra_conditions"].get("history"),
            checks["runs"].get(data["baseline"], {}),
            snapshot,
            exp.baseline_plan_version_id,
        )
        if checks["history"]["status"] == "incompatible":
            reject("C5", "历史数据与基线版本、业务量或指标口径不一致，请核对后再比较。")
        elif checks["history"]["status"] == "compared":
            checks["limits"].append(
                "已与用户提供的同口径历史汇总对照，偏差仅适用于当前输入。"
            )
        if "calibration" in raw and (
            reason := assess(
                raw.get("history"),
                checks["history"],
                checks["runs"].get(data["baseline"], {}),
            )
        ):
            reject("C5", reason)
            method = (
                raw["calibration"].get("method")
                if isinstance(raw["calibration"], dict)
                else None
            )
            profile = raw["calibration"] if isinstance(raw["calibration"], dict) else {}
            hist = checks["history"]
            enough = (
                type(profile.get("training_days")) is int
                and profile["training_days"] >= 20
                and len(snapshot["workloads"]) == 1
            )
            possible = method == "queue" and enough and not raw.get("role_calendars")
            checks["recheck"] = {
                "requires_confirmation": True,
                "previous_experiment_id": exp.id,
                "suggested_method": (
                    "auto" if profile["training_days"] >= 32 else "adaptive"
                )
                if possible
                else "queue",
                "reason": "保留原记录，对照最近完整工作日的排队和额外等待，再用后续日期复查。"
                if possible
                else "请提供当时的真实在岗时段、开班积压和暂停记录再复查，避免重复运行不变的假设。",
                "preserve_threshold": hist.get("max_relative_error"),
            }
            if "observed_wait_minutes" in hist:
                gap = hist["estimated_wait_minutes"] - hist["observed_wait_minutes"]
                checks["recheck"].update(
                    wait_gap_minutes=gap,
                    service_gap_minutes=hist["values"][0]["delta"] - gap,
                )
        profile = raw.get("calibration")
        choice = profile.get("selection") if isinstance(profile, dict) else None
        if isinstance(choice, dict) and "historical_mean_minutes" in checks["history"]:
            hist = checks["history"]
            value = hist["values"][0]
            source = choice.get("reference")
            if source in ("historical_mean", "adaptive", "weekday"):
                previous = source == "historical_mean"
                estimate = (
                    hist["historical_mean_minutes"] if previous else value["estimate"]
                )
                label = {
                    "historical_mean": "历史均值",
                    "adaptive": "滚动排队法",
                    "weekday": "相近工作日法",
                }[source]
                hist["selected_reference"] = {
                    "method": source,
                    "estimate": estimate,
                    "absolute_error": abs(value["actual"] - estimate),
                }
                note = f"{label}的历史平均绝对误差最小，本次估计 {estimate:.2f} 分钟。"
                days = choice.get("comparison_days")
                coverage = choice.get("within_limit")
                hits = coverage.get(source) if isinstance(coverage, dict) else None
                if (
                    isinstance(days, list)
                    and days
                    and type(hits) is int
                    and 0 <= hits <= len(days)
                ):
                    note += f"按本次误差上限，过去 {len(days)} 天中有 {hits} 天达标。"
                note += "仅用于核对人工基线，不能据此推断上线效果。"
                hist["selected_reference"]["note"] = note
                checks["limits"].append(note)
                if "recheck" in checks:
                    checks["recheck"]["reason"] += note
        if any(e.condition for e in model.workflow.edges):
            checks["limits"].append(
                "流程图上的自由文字条件仅作说明。执行只依据结构化分工、接手和复核规则。"
            )
        if any(r["operating_cost"] is None for r in checks["runs"].values()):
            checks["limits"].append("单价不足，无法比较用工与 AI 费用。")
        return {"summary": "分别计算用工费用、整班工资与 AI 费用，生成带依据的对照结论"}

    def review(_):
        for claim in checks["claims"]:
            if mismatch := verify_claim(claim, checks["evidence"]):
                reject("C6", "结论与证据不符 " + ",".join(mismatch))
        checks["briefs"] = []
        checks["basis"] = "假设推演"
        if "calibration" in raw:
            checks["basis"] = (
                "人工历史回测未通过" if feedback else "仅该日的人工基线达到误差要求"
            )
            checks["limits"].append("人工历史回测不能证明增员或 AI 导入的真实效果。")
            if (
                isinstance(raw["calibration"], dict)
                and raw["calibration"].get("check_type") == "同日诊断"
            ):
                checks["limits"].append(
                    "本次重用了原验证日期，仅用于定位偏差，不能算作新日期的验证。"
                )
                checks["basis"] = "同日诊断"
            if not feedback:
                value = checks["history"]["values"][0]
                checks["calibration_note"] = (
                    f"{checks['basis']}。平均办结时间实测 {value['actual']:.2f} 分钟，"
                    f"模拟 {value['estimate']:.2f} 分钟，相对偏差为 {value['relative_error']:.1%}。"
                    "请保留相同的人工基线和误差上限，用后续日期继续验证。"
                    "这次回测没有检验增员或引入 AI 的收益。"
                )
                if "selected_reference" in checks["history"]:
                    checks["calibration_note"] += checks["history"][
                        "selected_reference"
                    ]["note"]
        elif not feedback:
            reference = next(
                r.id
                for r in exp.runs
                if r.plan_version_id == exp.baseline_plan_version_id
            )
            checks["briefs"] = [
                pilot_brief(checks["evidence"], reference, r.id, objective, "ALL/ALL")
                for r in exp.runs
                if r.id != reference
            ]
        if exp.single_change and len(checks["briefs"]) == 1:
            brief = checks["briefs"][0]
            base, candidate = brief["baseline"], brief["candidate"]
            before, after = checks["runs"][base], checks["runs"][candidate]
            change = exp.single_change
            field = change["path"]
            label = "任务的 AI 分流比例"
            if field.startswith("role_capacities."):
                rid = field.split(".", 1)[1]
                label = next((r.name for r in model.roles if r.id == rid), rid) + "人数"
            note = f"本轮仅调整{label}，从 {change['old_value']} 到 {change['new_value']}。"
            if change["path"].startswith("role_capacities."):
                first, second = (
                    before["review_wait_minutes"],
                    after["review_wait_minutes"],
                )
                note += f"累计复核等待从 {first:.2f} 分钟到 {second:.2f} 分钟。"
                note += (
                    "本轮支持增员缓解复核排队的假设。"
                    if second < first and change["new_value"] > change["old_value"]
                    else "本轮未证实增员缓解复核排队。"
                )
            if budget := brief["budget"]:
                note += f"整班预算从 {budget['before']:.2f} 到 {budget['after']:.2f} {budget['unit']}。"
            checks["retest_result"] = note + "仅适用于本批来单。"
        if feedback:
            checks["claims"] = []
        return {"summary": "退回核对" if feedback else "逐项核对通过"}

    steps = [
        ("lead", "决策负责人", start),
        ("model", "业务建模专家", policy),
        ("run", "方案推演专家", simulation),
        ("report", "分析写作专家", analyze),
        ("audit", "独立复核专家", review, "verifier"),
    ]

    def progress(label, kind, status, elapsed, summary):
        if status == "done":
            history.append({"role": label, "summary": summary, "elapsed_ms": elapsed})

    if orchestrator == "openjiuwen":
        from app.integrations.jiuwen import run_workflow

        run_workflow("decision_review", steps, progress)
    else:
        for _, label, fn, *_rest in steps:
            progress(label, "tool", "done", None, fn({})["summary"])
    with _LOCK:
        _CACHE[scope] = {r["key"]: cache[r["key"]] for r in replay.records.values()}
        _CACHE.move_to_end(scope)
        while len(_CACHE) > 32:
            _CACHE.popitem(last=False)
    return dict(
        experiment_id=exp.id,
        model_version_id=model_id,
        snapshot_id=exp.snapshot_id,
        seed=exp.snapshot.seed,
        orchestrator=orchestrator,
        roles=history,
        checkpoints=replay.records,
        remediation=plan_replay(
            {name: list(row["dependencies"]) for name, row in replay.records.items()},
            [f["stage"] for f in feedback],
        ),
        rule_sources=[
            {"rule": e.rule_id, "document": e.document_id, "location": e.locator}
            for e in model.evidence
        ],
        status="returned" if feedback else "verified",
        feedback=feedback,
        **checks,
    )
