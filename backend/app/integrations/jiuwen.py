"""Small per-request workflows. Raw business context stays in the request closure."""

import asyncio
import inspect
from importlib.metadata import version
from time import monotonic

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

from .plan_guard import as_tool


def ensure_runtime():
    # Import and schema errors must fail startup in competition mode.
    as_tool()


class Operation(WorkflowComponent):
    def __init__(self, index, name, fn, progress):
        super().__init__()
        self.index, self.name, self.fn, self.progress = index, name, fn, progress

    async def invoke(self, inputs, session, context):
        if inputs["cursor"] != self.index:
            raise RuntimeError("工作流步骤顺序不符")
        started = monotonic()
        self.progress(self.name, "running", 0)
        try:
            result = self.fn()
            if inspect.isawaitable(result):
                await result
        except Exception:
            self.progress(self.name, "failed", round((monotonic() - started) * 1000))
            raise
        self.progress(self.name, "done", round((monotonic() - started) * 1000))
        return {"cursor": self.index + 1}


def run_workflow(name, steps, progress=lambda *args: None):
    """Execute on the host's worker thread. No retries of side-effecting operations."""

    async def execute():
        flow = Workflow(card=WorkflowCard(id=name, name=name, version="1"))
        flow.set_start_comp("start", Start(), inputs_schema={"cursor": "${cursor}"})
        previous = "start"
        for index, (key, label, fn) in enumerate(steps):
            flow.add_workflow_comp(
                key,
                Operation(index, label, fn, progress),
                inputs_schema={"cursor": "${" + previous + ".cursor}"},
            )
            flow.add_connection(previous, key)
            previous = key
        flow.set_end_comp(
            "end", End(), inputs_schema={"cursor": "${" + previous + ".cursor}"}
        )
        flow.add_connection(previous, "end")
        # Allow a complete model request plus validation and tool execution.
        session = create_workflow_session(envs={WORKFLOW_EXECUTE_TIMEOUT: 210})
        result = await flow.invoke({"cursor": 0}, session)
        if result.state != WorkflowExecutionState.COMPLETED or result.result["output"][
            "cursor"
        ] != len(steps):
            raise RuntimeError("工作流未完成")

    try:
        asyncio.run(execute())
    except Exception as exc:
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


def assist(db, reply, facts, answer, validate):
    from app.modules.assistant.actions import validate as parse_value
    from app.modules.plans.schemas import PlanConfig
    from app.modules.zpj_contracts import ValidationError
    from pydantic import ValidationError as Invalid

    page = facts["page"]
    model = facts.get("model", {}).get("content")
    current = facts.get("plan")
    steps = []
    state = {}
    trace = {"provider": "openJiuwen", "version": version("openjiuwen"), "steps": []}

    def progress(label, status, ms):
        record = {"name": label, "status": status, "duration_ms": ms}
        if status == "running":
            trace["steps"].append(record)
        else:
            trace["steps"][-1] = record
        reply.context = {
            **reply.context,
            "workflow": {**trace, "steps": list(trace["steps"])},
        }
        db.commit()

    def inspect_topic():
        facts["missing_inputs"] = [
            name
            for key, name in (
                ("question", "业务问题"),
                ("scenario", "业务场景"),
                ("goals", "业务目标"),
                ("evaluation", "评估重点"),
            )
            if not facts["topic"].get(key)
        ]
        facts["available_evidence"] = [
            {k: r[k] for k in ("name", "locator") if k in r}
            for r in facts["sources"]
            if "quote" in r
        ]

    def inspect_model():
        facts["rule_evidence"] = {
            r["task_type"]: {
                "ai_allowed": r.get("ai_allowed", True)
                and not r.get("human_only", False),
                "reviewer": r.get("ai_reviewer_id"),
            }
            for r in model["rules"]
        }

    async def inspect_plan():
        facts["rule_check"] = await as_tool().invoke(
            {"model": model, "plan": current["config"]}
        )

    def inspect_results():
        facts["computed_evidence"] = evidence_summary(facts)

    def respond():
        state["proposal"] = answer()

    async def check():
        proposal = state["proposal"]
        if (
            proposal
            and proposal.kind in ("patch_plan_config", "update_plan_config")
            and current
            and model
        ):
            try:
                value = parse_value(proposal.kind, proposal.value)
                if proposal.kind == "patch_plan_config":
                    value = current["config"] | value
                plan = PlanConfig.model_validate(value).model_dump(mode="json")
                checked = await as_tool().invoke({"model": model, "plan": plan})
            except (Invalid, ValidationError):
                checked = {
                    "valid": False,
                    "issues": ["方案格式不完整，请补充必要字段。"],
                }
            if not checked["valid"]:
                reply.text += "\n建议未通过规则校验，已保留原方案。" + "、".join(
                    checked["issues"]
                )
                return
        state["action"] = validate(proposal)

    steps.append(("scope", "检查课题与所选资料", inspect_topic))
    if model:
        steps.append(("policy", "核对角色和业务权限", inspect_model))
    if current and model:
        steps.append(("guard", "校验分工与复核岗位", inspect_plan))
    if "comparison" in facts:
        steps.append(("compare", "汇总方案差异与任务证据", inspect_results))
    steps.extend(
        [
            (
                "respond",
                [
                    "整理课题",
                    "解读业务模型",
                    "分析方案",
                    "解释对比指标",
                    "复盘与复验建议",
                ][page - 1],
                respond,
            ),
            ("verify", "验证建议和修改权限", check),
        ]
    )
    trace["plan"] = [label for _, label, _ in steps]
    run_workflow("workspace_" + str(page), steps, progress)
    return state.get("action")
