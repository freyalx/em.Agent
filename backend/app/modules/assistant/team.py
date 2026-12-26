"""One opt-in review. Models choose from verified facts, never supply measurements."""

import json
import re
from time import monotonic

from app.algorithms.decision import GOALS, pilot_brief
from app.integrations.llm.client import ModelUnavailable, complete
from app.integrations.llm.meter import measured
from app.modules.experiments.review import review_experiment
from app.modules.zpj_contracts import NotFoundError, ValidationError

PREVIEW = "五角色评审"
CONFIRM = "确认五角色评审"
METRICS = {
    "wait_minutes": ("平均排队等待", "分钟"),
    "human_minutes": ("总人工工时", "分钟"),
    "shift_budget": ("整班预算", ""),
    "response_time_minutes": ("平均办结时长", "分钟"),
    "human_operations": ("人工操作", "次"),
    "resolution_rate": ("解决率", "%"),
    "operating_cost": ("按实际工时计的运营成本", ""),
}
ROLES = [
    (
        "lead",
        "决策负责人",
        "按业务目标选首要指标。排队等待不含处理时间，办结用时包含等待和处理。",
    ),
    ("modeler", "业务建模专家", "从已核实的规则中选出与决策最相关的约束。"),
    ("planner", "方案推演专家", "在符合约束的入选方案中选择适合试点的一项。"),
    ("writer", "分析写作专家", "选择最应与主指标一起呈现的代价或局限。"),
    (
        "auditor",
        "独立复核专家",
        "独立核对业务目标、约束、数值和结论。若引用不符或存在越权，退回相应环节。",
    ),
]


def prepare_review(service, db, project, q):
    if (
        q.step not in (4, 5)
        or not q.experiment_id
        or q.proposal
        or q.plan_id
        or q.request_plan_bundle
        or q.comparison_plan_ids
        or q.workload
    ):
        raise ValidationError(
            message="请在已完成的模拟对比或追因复盘中选择实验，评审时不要附带修改。"
        )
    exp = service.get_experiment(db, q.experiment_id)
    if (
        exp.project_id != project.id
        or q.model_id
        and q.model_id != exp.model_version_id
    ):
        raise NotFoundError()
    if q.run_id and all(r.id != q.run_id for r in exp.runs):
        raise NotFoundError()
    if any(
        v not in (None, "ALL")
        for v in (q.comparison.business_category, q.comparison.time_bucket)
    ):
        raise ValidationError(
            message="正式评审只比较整轮结果，请先清除时段或任务筛选。"
        )
    facts = {
        "page": q.step,
        "sources": [{"experiment_id": exp.id, "snapshot_id": exp.snapshot_id}],
    }
    context = {
        "step": q.step,
        "experiment_id": exp.id,
        "model_id": exp.model_version_id,
    }
    if q.text.strip() == PREVIEW:
        facts["team"] = {
            "notice": f"本轮共 {len(exp.runs)} 个方案。系统先核对记录，再请五个角色评审。会把课题、约束摘要和汇总指标发给所选 HTTP 模型，最多调用五次，不启动新模拟。继续请输入「{CONFIRM}」。"
        }
        return context, facts
    report = review_experiment(db, service, exp, "direct", "full")
    if note := report.get("calibration_note"):
        facts["team"] = {"notice": note}
        return context, facts
    if report["status"] != "verified" or not report["claims"]:
        problem = next(iter(report["feedback"]), {"reason": "没有同口径的可比指标"})
        facts["team"] = {"notice": "已停止评审，未调用模型。" + problem["reason"]}
        return context, facts
    model = service.model_reader.get_confirmed_model(project.id, exp.model_version_id)
    constraints = []
    names = {r["id"]: r["name"] for r in model.roles}
    for rule in model.rules:
        if not rule["ai_allowed"] or rule.get("human_only"):
            constraints.append(rule["task_type"] + "须由人工办理")
        elif role := rule.get("ai_reviewer_id"):
            constraints.append(
                rule["task_type"] + "经 AI 处理后须由" + names[role] + "复核"
            )
    conditions = exp.snapshot.conditions
    topic = conditions.extra_conditions.get("topic") or project.draft
    goal = topic.get("question") if isinstance(topic, dict) else None
    if not goal and isinstance(topic, dict) and isinstance(topic.get("goals"), list):
        goal = "、".join(s for s in topic["goals"] if isinstance(s, str))
    if not isinstance(goal, str) or not goal.strip():
        raise ValidationError(message="请先明确本轮决策要解决的问题。")
    base = next(r.id for r in exp.runs if r.is_baseline)
    facts["team"] = {
        "goal": goal[:300],
        "constraints": constraints or ["不得超过已确认的岗位处理容量"],
        "baseline": base,
        "titles": {r.id: r.plan_title for r in exp.runs},
        "results": report["runs"],
        "currency": conditions.unit_costs.currency,
        "claims": report["claims"],
        "evidence": report["evidence"],
        "history": report["history"]["values"],
    }
    return context, facts


def display(metric, value, currency):
    label, unit = METRICS[metric]
    number = value * 100 if unit == "%" else value
    return f"{label} {number:.2f}{unit or currency}"


def run_team(data, settings, budget, db, reply):
    if "notice" in data:
        return data["notice"]
    if settings.provider != "http" or settings.orchestrator != "openjiuwen":
        return "正式评审需要 openJiuwen 和 HTTP 模型。当前未发起请求，仍可查看逐单复核结果。"
    if (
        budget.max_requests < len(ROLES)
        or budget.max_cost is not None
        or budget.max_tokens is not None
    ):
        return "当前请求预算不足或模型无法保证费用上界，已暂停评审。"
    from app.integrations.jiuwen import workflow_progress
    from app.integrations.review_team import run_review

    base, results = data["baseline"], data["results"]
    options = [
        k for k in METRICS if all(run.get(k) is not None for run in results.values())
    ]
    if "resolution_rate" not in options:
        return "没有可比较的同口径指标，已停止评审。"
    selected = {}
    handoffs = []
    deadline = budget.started + budget.seconds
    evidence_ids = []

    def choose(role, task, values):
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise ModelUnavailable("评审已达到时间上限")
        choices = {str(i): v for i, v in enumerate(values, 1)}
        text = (
            f"你是{role}。{task} 只能选一个现有编号。只输出 JSON 对象，格式为 "
            + '{"choice":"1"}。'
        )
        payload = {"目标": data["goal"], "前序交付": handoffs, "选项": choices}
        with measured(budget, settings, role, reply.id + "-" + role):
            raw = "".join(
                complete(
                    settings, text, payload, choice=True, timeout=min(60, remaining)
                )
            )
            try:
                fence = re.fullmatch(r"```(?:json)?(.*)```", raw.strip(), re.I | re.S)
                if fence:
                    raw = fence[1]
                answer = json.loads(raw)
                selection = str(answer["choice"])
                if selection not in choices or set(answer) != {"choice"}:
                    raise ValueError
            except (TypeError, ValueError, KeyError) as exc:
                raise ModelUnavailable(
                    role + "未返回有效选项，已停止，未自动重试"
                ) from exc
        if budget.paused or monotonic() > deadline:
            raise ModelUnavailable("已达到本轮预算上限")
        handoffs.append({"role": role, "result": choices[selection]})
        return int(selection) - 1

    def comparison(key, metric):
        label = display(metric, results[key][metric], data["currency"])
        prior = display(metric, results[base][metric], data["currency"])
        return (
            f"《{data['titles'][key]}》{label}，参照《{data['titles'][base]}》{prior}。"
        )

    def execute(index, criteria):
        _name, role, task = ROLES[index]
        task += criteria
        if index == 0:
            primary = options
            if any(word in data["goal"] for word in ("等待", "排队")):
                primary = [k for k in options if k != "response_time_minutes"]
            pick = choose(
                role,
                task,
                [METRICS[k][0] for k in primary]
                + ["没有匹配目标的指标，退回确认业务目标"],
            )
            if pick == len(primary):
                raise ModelUnavailable("现有指标不能回答业务问题，请补充指标或调整目标")
            selected["metric"] = primary[pick]
        elif index == 1:
            choose(role, task, data["constraints"])
        elif index == 2:
            metric = selected["metric"]

            def score(key):
                return results[key][metric] * (-1 if metric == "resolution_rate" else 1)

            eligible = [
                k
                for k in results
                if results[k]["resolution_rate"] >= results[base]["resolution_rate"]
            ]
            best = min(score(k) for k in eligible)
            eligible = (
                [base]
                if score(base) == best
                else [k for k in eligible if score(k) == best]
            )
            lines = [
                comparison(k, metric)
                if k != base
                else "没有更优的可行对照，暂时保留参照方案。"
                for k in eligible
            ]
            lines.append("暂缓试点，先核实关键前提。")
            pick = choose(role, task, lines)
            selected["run"] = eligible[pick] if pick < len(eligible) else None
        elif index == 3:
            key = selected["run"]
            other = []
            limits = []
            if key and key != base:
                other = [
                    k
                    for k in options
                    if k != selected["metric"] and results[key][k] != results[base][k]
                ]
                limits = [comparison(key, k) for k in other]
                evidence_ids.extend(
                    [key + "/" + selected["metric"], base + "/" + selected["metric"]]
                )
            if "shift_budget" not in options:
                limits.append("价格资料不足，暂不能判断整班预算。")
            limits.append("试点前还需核对高峰时段的排班与实际处理速度。")
            choice = choose(role, task, limits)
            if choice < len(other):
                metric = other[choice]
                evidence_ids.extend([key + "/" + metric, base + "/" + metric])
        else:
            key = selected["run"]
            relevant = [c for c in data["claims"] if c["subject"] == key]
            if (
                key
                and key != base
                and not any(c["metric"] == selected["metric"] for c in relevant)
            ):
                raise ModelUnavailable("缺少主指标的原始证据")
            facts = [
                {METRICS[c["metric"]][0]: [c["value"], results[base][c["metric"]]]}
                for c in relevant
                if c["metric"] in METRICS
            ]
            task += f" 独立复算值（候选、参照）{facts}。解决率为小数。核定约束{data['constraints']}。历史偏差{data['history']}。没有实测依据时不得承诺实际收益。"
            selected["accepted"] = (
                choose(
                    role,
                    task,
                    ["核对通过", "退回业务建模", "退回方案推演", "退回分析写作"],
                )
                == 0
            )
        return handoffs[-1]["result"]

    engine = run_review(
        ROLES, execute, workflow_progress("expert_review", db, reply), budget
    )
    key = selected["run"]
    conditions = []
    if selected["accepted"] and key and key != base:
        objective = next(k for k, v in GOALS.items() if v[0] == selected["metric"])
        brief = pilot_brief(data["evidence"], base, key, objective, "ALL/ALL")
        selected["trial_decision"] = brief["decision"]
        for pair in (brief["quality"], brief["budget"]):
            if pair:
                evidence_ids.extend(
                    k for k in pair["evidence_ids"] if k not in evidence_ids
                )
        if brief["budget"] and brief["decision"] == "budget_review":
            cost = comparison(key, "shift_budget")
            if cost not in (handoffs[2]["result"], handoffs[3]["result"]):
                conditions.append(cost)
        conditions.append(brief["reason"])
    reply.context = reply.context | {
        "team": {
            "handoffs": handoffs,
            "evidence_ids": evidence_ids,
            **engine,
            **selected,
        }
    }
    if not selected["accepted"]:
        return "独立复核未通过，" + handoffs[-1]["result"] + "。本轮不输出试点建议。"
    scope = "仅适用于本轮模拟条件。"
    if data["history"]:
        scope += "参照方案与历史记录的偏差见复核结果。"
    return "\n".join(
        [
            handoffs[2]["result"],
            handoffs[3]["result"],
            *conditions,
            "执行时须遵守的规则为“" + handoffs[1]["result"] + "”。",
            scope,
        ]
    )
