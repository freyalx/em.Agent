"""Request-local openJiuwen graphs. Only JSON business values cross graph edges."""

import asyncio
import inspect
from importlib.metadata import version
from time import monotonic

from app.algorithms.allocation import screen
from app.modules.assistant import bundles
from openjiuwen.core.foundation.tool import tool
from openjiuwen.core.session import WORKFLOW_EXECUTE_TIMEOUT
from openjiuwen.core.workflow import (
    End,
    Start,
    Workflow,
    WorkflowCard,
    WorkflowComponent,
    WorkflowExecutionState,
    create_workflow_session,
)

from ecosystem_assets import bottleneck_advisor, plan_guard


@tool(
    name="screen",
    description="依据已确认业务量、复核责任及排班计算可行分流比例",
    input_params={
        "type": "object",
        "properties": {"model": {"type": "object"}, "scenario": {"type": "object"}},
        "required": ["model", "scenario"],
    },
    auto_extract=False,
)
def capacity_tool(model, scenario):
    try:
        return {"allocation": screen(model, scenario)}
    except ValueError as exc:
        return {"error": str(exc)}


def ensure_runtime():
    for module in (plan_guard, bottleneck_advisor, bundles):
        module.as_tool()


class Operation(WorkflowComponent):
    def __init__(self, label, kind, fn, progress):
        super().__init__()
        self.label, self.kind, self.fn, self.progress = label, kind, fn, progress

    async def invoke(self, inputs, session, context):
        start = monotonic()
        self.progress(self.label, self.kind, "running", 0, "执行中")
        try:
            data = inputs["payload"]
            value = await self.fn(data)
            if value is not None:
                data = value
            summary = data.get("summary", "已处理")
        except Exception:
            self.progress(
                self.label,
                self.kind,
                "failed",
                round((monotonic() - start) * 1000),
                "执行中断",
            )
            raise
        self.progress(
            self.label, self.kind, "done", round((monotonic() - start) * 1000), summary
        )
        return {"payload": data}


def run_workflow(
    name, steps, progress=lambda *args: None, *, payload=None, branches=None
):
    """Each node returns the next node's input. Conditional leaves have no side effects on failure."""
    errors = []

    def capture(fn):
        async def wrapped(data):
            try:
                value = fn(data) if inspect.signature(fn).parameters else fn()
                return await value if inspect.isawaitable(value) else value
            except Exception as error:
                errors.append(error)
                raise

        return wrapped

    async def execute():
        flow = Workflow(card=WorkflowCard(id=name, name=name, version="2"))
        flow.set_start_comp("start", Start(), inputs_schema={"payload": "${payload}"})
        previous = "start"

        def schema(source):
            return {"payload": "${" + source + ".payload}"}

        def add(step, source):
            key, label, fn, *kind = step
            flow.add_workflow_comp(
                key,
                Operation(label, kind[0] if kind else "tool", capture(fn), progress),
                inputs_schema=schema(source),
            )
            return key

        for step in steps:
            key = add(step, previous)
            flow.add_connection(previous, key)
            previous = key
        flow.set_end_comp("end", End(), inputs_schema=schema(previous))
        if branches:
            for branch in branches:
                key = add(branch, previous)
                flow.add_connection(key, "end")

            def route(session):
                return (
                    "reject"
                    if session.get_global_state(previous + ".payload.blocked")
                    is not False
                    else "accept"
                )

            flow.add_conditional_connection(previous, route)
        else:
            flow.add_connection(previous, "end")
        session = create_workflow_session(envs={WORKFLOW_EXECUTE_TIMEOUT: 210})
        result = await flow.invoke({"payload": payload or {"workflow": name}}, session)
        if result.state != WorkflowExecutionState.COMPLETED:
            raise RuntimeError("工作流未完成")
        return result.result["output"]["payload"]

    try:
        return asyncio.run(execute())
    except Exception as exc:
        from app.modules.zpj_contracts import ContractError

        if errors and isinstance(errors[0], ContractError):
            raise errors[0] from exc
        raise RuntimeError("openJiuwen 工作流执行中断") from exc


def evidence_summary(facts):
    """Do arithmetic before asking the model to interpret selected evidence."""
    rows = facts["comparison"]["summary"]
    selected = facts.get("selected_run_id")
    summary = {
        "baseline": next((r["plan_title"] for r in rows if r["is_baseline"]), None),
        "selected": next(
            (r["plan_title"] for r in rows if r["run_id"] == selected), None
        ),
    }
    # Different metrics count different things: created tasks, completions,
    # operations and events. Only the resolution denominator counts arrivals.
    base = next((r for r in rows if r["is_baseline"]), None)
    reference = {m["metric_key"]: m for m in base["metrics"]} if base else {}
    totals = {}
    changes = {}
    for row in rows:
        diff = {}
        for m in row["metrics"]:
            key = m["metric_key"]
            if key == "resolution_rate":
                totals[row["run_id"]] = m["sample_count"]
            prior = reference.get(key)
            if (
                row["is_baseline"]
                or not prior
                or m["value"] is None
                or prior["value"] is None
                or m["unit"] != prior["unit"]
            ):
                continue
            ratio = m["unit"] == "ratio"
            diff[key] = {
                "change": round(
                    (m["value"] - prior["value"]) * (100 if ratio else 1), 4
                ),
                "unit": "百分点" if ratio else m["unit"],
            }
        if diff:
            changes[row["run_id"]] = diff
    summary["arrivals_by_run"] = totals
    summary["changes_from_baseline"] = changes
    waits = {}
    for r in facts["comparison"].get("stage_distribution", []):
        candidates = [s for s in r["stages"] if s["total_wait_minutes"] > 0]
        if candidates:
            top = max(candidates, key=lambda s: s["total_wait_minutes"])
            waits[r["run_id"]] = {
                "stage": top["stage"],
                "total_wait_minutes": round(top["total_wait_minutes"], 3),
            }
    summary["longest_total_wait_by_run"] = waits
    summary["displayed_events_only"] = {
        "count": len(facts.get("events", [])),
        "total_matching": facts.get("event_total"),
        "page": facts.get("event_filter", {}).get("page"),
        "wait_minutes": round(
            sum(e["wait_minutes"] for e in facts.get("events", [])), 3
        ),
        "work_minutes": round(
            sum(e["work_minutes"] for e in facts.get("events", [])), 3
        ),
    }
    return summary


def workflow_progress(name, db, reply):
    trace = {
        "provider": "openJiuwen",
        "version": version("openjiuwen"),
        "name": name,
        "steps": [],
        "plan": [],
    }
    transitions = []

    def progress(label, kind, status, ms, summary):
        record = {
            "name": label,
            "type": kind,
            "status": status,
            "duration_ms": ms,
            "summary": summary,
        }
        if status == "running":
            trace["steps"].append(record)
            trace["plan"].append(label)
        else:
            trace["steps"][-1] = record
        transitions.append(record)
        reply.context = {
            **reply.context,
            "workflow": {
                **trace,
                "steps": list(trace["steps"]),
                "plan": list(trace["plan"]),
                "transitions": list(transitions),
            },
        }
        db.commit()

    return progress


def assist(db, reply, facts, answer, validate, *, online=True):
    from app.modules.assistant.actions import validate as parse_value
    from app.modules.assistant.schemas import Proposal
    from app.modules.plans.schemas import PlanConfig
    from app.modules.zpj_contracts import ValidationError
    from pydantic import ValidationError as Invalid

    page = facts["page"]
    name = {
        2: "business_model_flow",
        3: "plan_cocreate_flow",
        4: "decision_review_flow",
        5: "decision_review_flow",
    }.get(page, "topic_flow")
    progress = workflow_progress(name, db, reply)
    result = None

    def prepare(data):
        f = data["facts"]
        f["missing_inputs"] = [
            label
            for key, label in [
                ("question", "业务问题"),
                ("scenario", "业务场景"),
                ("goals", "业务目标"),
                ("evaluation", "评估重点"),
            ]
            if not f["topic"].get(key)
        ]
        f["available_evidence"] = [
            {k: r[k] for k in ("name", "locator") if k in r}
            for r in f["sources"]
            if "quote" in r
        ]
        content = f.get("model", {}).get("content")
        if content:
            f["rule_evidence"] = {
                r["task_type"]: {
                    "ai_allowed": r.get("ai_allowed", True)
                    and not r.get("human_only", False),
                    "reviewer": r.get("ai_reviewer_id"),
                }
                for r in content["rules"]
            }
        return {
            "facts": f,
            "summary": f"核对 {len(f['available_evidence'])} 条引用，{len(f.get('rule_evidence', {}))} 类任务",
        }

    async def bundle(data):
        f = data["facts"]
        if f.get("scenario") and "allocation" not in f:
            result = await capacity_tool.invoke(
                {"model": f["model"]["content"], "scenario": f["scenario"]}
            )
            if result.get("error"):
                from app.integrations.llm.client import ModelUnavailable

                raise ModelUnavailable(result["error"])
            f["allocation"] = result["allocation"]
            reply.context = reply.context | {"capacity_range": f["allocation"]["range"]}
        f["bundle_template"] = await bundles.as_tool().invoke(
            {
                "model": f["model"]["content"]
                | ({"allocation": f["allocation"]} if "allocation" in f else {})
            }
        )
        return {
            "facts": f,
            "summary": f"生成 {len(f['bundle_template']['plans'])} 套参考配置",
        }

    async def inspect_plan(data):
        f = data["facts"]
        f["rule_check"] = await plan_guard.as_tool().invoke(
            {"model": f["model"]["content"], "plan": f["plan"]["config"]}
        )
        return {
            "facts": f,
            "summary": f"当前方案 {len(f['rule_check']['issues'])} 项问题",
        }

    async def compare(data):
        f = data["facts"]
        f["computed_evidence"] = evidence_summary(f)
        if "advisor_inputs" in f:
            f["insights"] = await bottleneck_advisor.as_tool().invoke(
                f.pop("advisor_inputs")
            )
        return {
            "facts": f,
            "summary": f"核对 {len(f.get('insights', {}).get('evidence_bank', {}))} 组证据",
        }

    def respond(data):
        facts.update(data["facts"])
        facts.pop("advisor_inputs", None)
        proposal = answer()
        output = {
            "text": reply.text,
            "insights": facts.get("insights"),
            "proposal": proposal.model_dump(mode="json") if proposal else None,
        }
        if output["insights"] and online:
            reply.text = ""
        return {**output, "summary": "已生成待审建议" if proposal else "已生成回答"}

    async def check(data):
        raw = data.get("proposal")
        errors = []
        configs = []
        if raw and page == 3:
            try:
                kind = raw["kind"]
                if kind == "create_plan_bundle":
                    configs = [
                        item["config"]
                        for item in parse_value(kind, raw["value"])["plans"]
                    ]
                elif (
                    kind in ("patch_plan_config", "update_plan_config")
                    and "plan" in facts
                ):
                    value = parse_value(kind, raw["value"])
                    if kind == "patch_plan_config":
                        value = facts["plan"]["config"] | value
                    configs = [PlanConfig.model_validate(value).model_dump(mode="json")]
                for config in configs:
                    checked = await plan_guard.as_tool().invoke(
                        {"model": facts["model"]["content"], "plan": config}
                    )
                    errors.extend(checked["issues"])
                if kind == "create_plan_bundle" and not errors:
                    raw["value"] = bundles.checked_bundle(
                        facts["model"]["content"], raw["value"]
                    )
            except (Invalid, ValidationError, KeyError):
                errors.append("请核对分工、复核规则及不同方案的分流比例")
        return {
            "proposal": raw,
            "blocked": bool(errors),
            "errors": errors,
            "summary": f"校验 {len(configs)} 套配置，{len(errors)} 项问题",
        }

    def accept(data):
        nonlocal result
        raw = data.get("proposal")
        if data.get("insights") and online:
            from app.modules.assistant.verification import verify_explanation

            reply.text = verify_explanation(data["text"], data["insights"])
        result = validate(Proposal.model_validate(raw) if raw else None)
        if data.get("insights") and online:
            return {
                "summary": "证据核对通过"
                if reply.text == data["text"]
                else "数字或编号不符，已切换为确定性摘要"
            }
        return {"summary": "建议待用户确认" if result else "完成核对，未创建建议"}

    def reject(data):
        reply.text += "\n建议未通过规则校验，已保留原方案。" + "、".join(data["errors"])
        return {"summary": "已拦截不合规建议"}

    steps = [
        ("scope", "读取模型与业务约束" if page == 3 else "核对课题与资料", prepare)
    ]
    if facts.get("bundle_requested"):
        steps.append(("bundle", "build_plan_bundle_candidates", bundle))
    if facts.get("plan"):
        steps.append(("guard", "check_business_plan · 当前方案", inspect_plan))
    if "comparison" in facts:
        steps.append(
            (
                "compare",
                "analyze_experiment_insights"
                if "advisor_inputs" in facts
                else "核对时间切片",
                compare,
            )
        )
    steps.append(
        (
            "respond",
            [
                "整理课题",
                "解读业务模型",
                "生成候选方案" if facts.get("bundle_requested") else "分析方案",
                "解释对比指标",
                "复盘与复验建议",
            ][page - 1],
            respond,
            "llm" if online else "tool",
        )
    )
    branches = None
    if page == 3:
        steps.append(("check", "check_business_plan · 建议配置", check, "tool"))
        branches = [
            ("accept", "验证建议与修改权限", accept, "verifier"),
            ("reject", "拦截并提示修正", reject, "verifier"),
        ]
    else:
        steps.append(
            (
                "verify",
                "核对证据编号与数值" if "comparison" in facts else "校验原文与修改权限",
                accept,
                "verifier",
            )
        )
    run_workflow(name, steps, progress, payload={"facts": facts}, branches=branches)
    return result
