"""Check staff capacity, mandatory review and allocation rules. Pure and offline."""

from typing import Annotated, Literal

try:
    from pydantic import BaseModel, Field, StrictBool, StrictInt, StringConstraints
except ImportError:
    # The standalone CLI works without the optional Pydantic v2 / SDK stack.
    from ._stdlib import validate as _validate
else:
    TaskName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    Capacity = Annotated[StrictInt, Field(ge=0)]

    class Role(BaseModel):
        id: str = Field(min_length=1)

    class Policy(BaseModel):
        task_type: TaskName
        ai_allowed: StrictBool = False
        human_only: StrictBool = False
        ai_reviewer_id: str | None = None

    class Model(BaseModel):
        roles: list[Role]
        capacities: dict[str, Capacity]
        rules: list[Policy]

    class Allocation(BaseModel):
        task_type: TaskName
        role_id: str | None = None
        handler_type: Literal["human", "hybrid", "ai"]
        ai_share: float = Field(default=0, ge=0, le=1, strict=True)

    class Review(BaseModel):
        reviewer_role_id: str
        required: StrictBool = True
        trigger: str

    class Plan(BaseModel):
        role_capacities: dict[str, Capacity] = Field(default_factory=dict)
        task_allocations: list[Allocation]
        review_rules: list[Review] = Field(default_factory=list)

    class CheckRequest(BaseModel):
        model: Model
        plan: Plan

    def _validate(model, plan):
        data = CheckRequest.model_validate({"model": model, "plan": plan})
        return data.model, data.plan


def check_plan(model: dict, plan: dict) -> dict:
    """Validate a staffing plan against its current business model without changing it."""
    model, config = _validate(model, plan)
    issues = []
    roles = {role.id for role in model.roles}
    capacities = model.capacities | config.role_capacities
    human_only = {
        rule.task_type for rule in model.rules if not rule.ai_allowed or rule.human_only
    }

    def check_role(path: str, role_id: str, required: bool) -> None:
        capacity = capacities.get(role_id, 0)
        if role_id not in roles:
            issues.append(f"{path}：岗位 {role_id} 不存在")
        elif required and (type(capacity) not in (int, float) or capacity <= 0):
            issues.append(f"{path}：岗位 {role_id} 无可用容量")

    if not config.task_allocations:
        issues.append("task_allocations：至少需要一条任务分工")
    permitted_tasks = {rule.task_type for rule in model.rules}
    assigned = set()
    for i, task in enumerate(config.task_allocations):
        path = f"task_allocations[{i}]"
        if task.task_type not in permitted_tasks:
            issues.append(f"{path}：{task.task_type} 未在制度中声明")
        if task.task_type in assigned:
            issues.append(f"{path}：{task.task_type} 分工重复，请合并为一条")
        assigned.add(task.task_type)
        needs_human = task.handler_type in ("human", "hybrid")
        if task.role_id:
            check_role(f"{path}.role_id", task.role_id, needs_human)
        elif needs_human:
            issues.append(f"{path}.role_id：人工或混合处理必须指定岗位")
        if task.handler_type == "ai" and task.ai_share != 1:
            issues.append(
                f"{path}.ai_share：全量 AI 处理占比必须为 1，部分使用请选择混合处理"
            )
        if task.handler_type == "human" and task.ai_share > 0:
            issues.append(f"{path}.ai_share：纯人工处理的 AI 占比必须为 0")
        if task.task_type in human_only and (
            task.handler_type != "human" or task.ai_share > 0
        ):
            issues.append(f"{path}：{task.task_type} 仅允许人工处理")
    for missing in sorted(permitted_tasks - assigned):
        issues.append(f"task_allocations：{missing} 缺少分工")
    for rule in model.rules:
        reviewer = rule.ai_reviewer_id
        task_type = rule.task_type
        if not reviewer or not task_type:
            continue
        uses_ai = any(
            t.task_type == task_type and t.handler_type != "human"
            for t in config.task_allocations
        )
        if uses_ai and not any(
            r.required
            and r.reviewer_role_id == reviewer
            and r.trigger in ("ai_handled", "all", task_type, f"ai_task:{task_type}")
            for r in config.review_rules
        ):
            issues.append(f"{task_type} 使用 AI 时须按业务模型安排人工复核")
    for i, rule in enumerate(config.review_rules):
        check_role(
            f"review_rules[{i}].reviewer_role_id", rule.reviewer_role_id, rule.required
        )
    for role_id in config.role_capacities:
        check_role("role_capacities", role_id, False)
    return {"valid": not issues, "issues": issues}


def as_tool():
    """Return a native openJiuwen LocalFunction without requiring it for CLI usage."""
    from openjiuwen.core.foundation.tool import tool

    return tool(
        name="check_business_plan",
        description="校验岗位容量、人工权限及强制复核",
        input_params=CheckRequest.model_json_schema(),
        auto_extract=False,
    )(check_plan)
