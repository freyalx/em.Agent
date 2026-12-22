"""Candidate designs. No database writes, even when invoked as a native tool."""

from app.integrations.plan_guard import check_plan
from app.modules.plans.schemas import NonBlank, PlanConfig
from app.modules.zpj_contracts import Schema, ValidationError
from pydantic import Field


class GuardCheck(Schema):
    valid: bool
    issues: list[str]


class PlanBundleItem(Schema):
    title: NonBlank
    change_note: NonBlank
    design_goal: NonBlank
    expected_benefit: NonBlank
    potential_risk: NonBlank
    assumptions: list[str]
    config: PlanConfig
    guard_check: GuardCheck | None = None


class PlanBundle(Schema):
    plans: list[PlanBundleItem] = Field(min_length=3, max_length=3)


def config_fingerprint(model: dict, config: dict) -> tuple:
    """Compare effective staffing and routing, independent of labels and row order."""
    plan = PlanConfig.model_validate(config)
    return (
        tuple(sorted((model["capacities"] | plan.role_capacities).items())),
        tuple(
            sorted(
                (a.task_type, a.handler_type, a.role_id or "", a.ai_share)
                for a in plan.task_allocations
            )
        ),
        tuple(
            sorted((r.reviewer_role_id, r.trigger, r.required) for r in plan.review_rules)
        ),
    )


def build_plan_bundle_candidates(model: dict) -> dict:
    """Create three policy-constrained reference allocations for the confirmed model."""
    designs = [
        (
            0,
            "A · 现状人工审核（0%）",
            "建立人工参照",
            "便于衡量引入 AI 后的变化",
            "高峰期人工排队",
        ),
        (
            1,
            "B · AI 全量预审（100%）",
            "覆盖全部可试点任务",
            "减少人工初审工时",
            "异常接手及逐单复核可能形成排队",
        ),
        (
            0.5,
            "C · AI 部分预审（50%）",
            "控制试点范围",
            "缓解集中复核压力",
            "抽样波动可能影响短期收益",
        ),
    ]
    plans = []
    for share, title, goal, benefit, risk in designs:
        tasks = {}
        reviews = {}
        for rule in model["rules"]:
            task = rule["task_type"]
            ratio = (
                share
                if all(
                    r["ai_allowed"] and not r.get("human_only")
                    for r in model["rules"]
                    if r["task_type"] == task
                )
                else 0
            )
            tasks[task] = {
                "task_type": task,
                "handler_type": {0: "human", 1: "ai", 0.5: "hybrid"}[ratio],
                "role_id": rule["role_id"],
                "ai_share": ratio,
            }
            reviewer = rule.get("ai_reviewer_id")
            if ratio and reviewer:
                reviews[task, reviewer] = {
                    "name": task + "逐单复核",
                    "trigger": "ai_task:" + task,
                    "reviewer_role_id": reviewer,
                    "required": True,
                }
        config = PlanConfig(
            task_allocations=list(tasks.values()),
            review_rules=list(reviews.values()),
            role_capacities=model["capacities"],
            assumptions=model.get("assumptions", []),
        ).model_dump(mode="json")
        plans.append(
            {
                "title": title,
                "change_note": goal,
                "design_goal": goal,
                "expected_benefit": benefit,
                "potential_risk": risk,
                "assumptions": config["assumptions"],
                "config": config,
                "guard_check": check_plan(model, config),
            }
        )
    return {"plans": plans}


def checked_bundle(model, value):
    bundle = PlanBundle.model_validate(value).model_dump(mode="json")
    required = {r["task_type"] for r in model["rules"]}
    signatures = set()
    for item in bundle["plans"]:
        config = item["config"]
        check = check_plan(model, config)
        if model["capacities"] | config["role_capacities"] != model["capacities"]:
            check["issues"].append("分流对照方案须保留原有岗位人数")
        allocations = config["task_allocations"]
        for assignment in allocations:
            role = assignment["role_id"]
            if assignment["ai_share"] and not model["capacities"].get(role):
                check["issues"].append("AI 分工必须保留可接手异常的人工岗位")
        if {a["task_type"] for a in allocations} != required:
            check["issues"].append("任务分工必须逐项覆盖当前模型，不得增删任务")
        if check["issues"]:
            raise ValidationError(
                message="方案未通过校验：" + "、".join(check["issues"])
            )
        item["guard_check"] = check
        signatures.add(
            tuple(sorted((a["task_type"], a["ai_share"]) for a in allocations))
        )
    if len(signatures) != 3:
        raise ValidationError(
            message="请提供三套不同分流比例的方案，并确认有允许 AI 的任务。"
        )
    return bundle


def as_tool():
    from openjiuwen.core.foundation.tool import tool

    return tool(
        name="build_plan_bundle_candidates",
        description="按业务模型设计人工、全量及部分预审方案",
        input_params={
            "type": "object",
            "properties": {"model": {"type": "object"}},
            "required": ["model"],
        },
        auto_extract=False,
    )(build_plan_bundle_candidates)
