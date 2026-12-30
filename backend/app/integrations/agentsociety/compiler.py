from app.modules.zpj_contracts import ConflictError, ValidationError

from .schemas import CompiledSimulationConfig, SimulationRunRequest


def compile_simulation_config(
    request: SimulationRunRequest,
) -> CompiledSimulationConfig:
    plan, model = request.plan, request.model
    if plan.status != "frozen":
        raise ConflictError("plan_version_mismatch", "仅已定版方案可进入仿真运行")
    if not (
        plan.project_id == request.project_id == model.project_id
        and plan.model_version_id == model.id
    ):
        raise ConflictError(
            "plan_version_mismatch", "方案、模型和仿真请求必须属于同一项目和模型版本"
        )
    roles = model.capacities | plan.config.role_capacities
    for role, calendar in request.snapshot.extra_conditions.get(
        "role_calendars", {}
    ).items():
        if role not in roles:
            raise ValidationError(message=f"排班引用了不存在的岗位 {role}")
        if max(calendar.get("staffing") or [0]) > roles[role]:
            raise ValidationError(message=f"{role} 分时人数超过方案岗位人数")
        if calendar.get("opening_load_minutes", 0) and not roles[role]:
            raise ValidationError(message=f"{role} 有期初积压，但无人接手")
    return CompiledSimulationConfig(
        project_id=request.project_id,
        experiment_id=request.experiment_id,
        run_id=request.run_id,
        model_version_id=model.id,
        plan_version_id=plan.id,
        roles=roles,
        allocations=[
            item.model_dump(mode="json") for item in plan.config.task_allocations
        ],
        review_rules=[
            rule.model_dump(mode="json") for rule in plan.config.review_rules
        ],
        **request.snapshot.model_dump(mode="json"),
    )


def local_inputs(config: CompiledSimulationConfig) -> dict:
    """Compile each workload once. Only the executable rules enter the SDK process."""
    data = config.model_dump(mode="json")
    assignments = {a["task_type"]: a for a in data.pop("allocations")}
    missing = {w.task_type for w in config.workloads} - assignments.keys()
    if missing:
        raise ValidationError(
            "missing_allocation",
            "以下任务未设置分工，请补充后再运行：" + "、".join(sorted(missing)),
        )
    reviews = [r for r in data.pop("review_rules") if r["required"]]
    supported = {
        "all",
        "ai_handled",
        *assignments,
        *("ai_task:" + task for task in assignments),
    }
    supported.update(w.business_category for w in config.workloads)
    if any(r["trigger"] not in supported for r in reviews):
        raise ValidationError(
            "unsupported_trigger",
            "存在无法执行的复核条件，请使用指定任务、全部任务或 AI 经手条件",
        )
    for item in data["workloads"]:
        task = item["task_type"]
        a = assignments[task]
        human = {"all", task, item["business_category"]}
        ai = human | {"ai_handled", "ai_task:" + task}
        item.update(
            owner=a["role_id"],
            ai_cost=a["ai_unit_cost"],
            share={"human": 0.0, "ai": 1.0}.get(a["handler_type"], a["ai_share"]),
            human_reviews=[r for r in reviews if r["trigger"] in human],
            ai_reviews=[r for r in reviews if r["trigger"] in ai],
        )
    data["extra_conditions"] = {
        k: v
        for k, v in data["extra_conditions"].items()
        if k
        in {
            "task_timeout_minutes",
            "ai_parallelism",
            "arrival_weights",
            "intake_delay_minutes",
            "role_calendars",
        }
    }
    return data
