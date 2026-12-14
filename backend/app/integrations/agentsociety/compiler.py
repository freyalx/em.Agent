from app.modules.zpj_contracts import ConflictError

from .schemas import CompiledSimulationConfig, SimulationRunRequest


def compile_simulation_config(request: SimulationRunRequest) -> CompiledSimulationConfig:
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
    return CompiledSimulationConfig(
        project_id=request.project_id,
        experiment_id=request.experiment_id,
        run_id=request.run_id,
        model_version_id=model.id,
        plan_version_id=plan.id,
        roles=model.capacities | plan.config.role_capacities,
        allocations=[item.model_dump(mode="json") for item in plan.config.task_allocations],
        review_rules=[rule.model_dump(mode="json") for rule in plan.config.review_rules],
        **request.snapshot.model_dump(mode="json"),
    )
