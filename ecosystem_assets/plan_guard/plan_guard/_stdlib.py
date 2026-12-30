"""Validate JSON inputs when running without the optional Pydantic / SDK stack."""

from types import SimpleNamespace


def _require(value, kind, label):
    if type(value) is not kind:
        raise ValueError(f"{label} 应为 {kind.__name__}")
    return value


def _text(value, field, *, optional=False):
    if optional and value is None:
        return None
    text = _require(value, str, field)
    if field == "task_type":
        text = text.strip()
    if not text and field in ("id", "task_type"):
        raise ValueError(f"{field} 不能为空")
    return text


def _capacities(values):
    for value in _require(values, dict, "capacities").values():
        if _require(value, int, "capacity") < 0:
            raise ValueError("岗位容量不能为负数")
    return values


def _rows(data, name, *, optional=False):
    items = data.get(name, []) if optional else data[name]
    for item in _require(items, list, name):
        yield _require(item, dict, name)


def _allocation(row):
    handler = row["handler_type"]
    share = row.get("ai_share", 0)
    if handler not in ("human", "hybrid", "ai"):
        raise ValueError("handler_type 只支持 human、hybrid 和 ai")
    if type(share) not in (float, int) or not 0 <= share <= 1:
        raise ValueError("ai_share 必须是 0 到 1 的数值")
    return SimpleNamespace(
        task_type=_text(row["task_type"], "task_type"),
        role_id=_text(row.get("role_id"), "role_id", optional=True),
        handler_type=handler,
        ai_share=share,
    )


def validate(model, plan):
    """Map only declared fields to the shared rule evaluator's input attributes."""
    _require(model, dict, "model")
    _require(plan, dict, "plan")
    return SimpleNamespace(
        roles=[SimpleNamespace(id=_text(r["id"], "id")) for r in _rows(model, "roles")],
        capacities=_capacities(model["capacities"]),
        rules=[
            SimpleNamespace(
                task_type=_text(r["task_type"], "task_type"),
                ai_allowed=_require(r.get("ai_allowed", False), bool, "ai_allowed"),
                human_only=_require(r.get("human_only", False), bool, "human_only"),
                ai_reviewer_id=_text(r.get("ai_reviewer_id"), "ai_reviewer_id", optional=True),
            )
            for r in _rows(model, "rules")
        ],
    ), SimpleNamespace(
        role_capacities=_capacities(plan.get("role_capacities", {})),
        task_allocations=[_allocation(r) for r in _rows(plan, "task_allocations")],
        review_rules=[
            SimpleNamespace(
                reviewer_role_id=_text(r["reviewer_role_id"], "reviewer_role_id"),
                required=_require(r.get("required", True), bool, "required"),
                trigger=_text(r["trigger"], "trigger"),
            )
            for r in _rows(plan, "review_rules", optional=True)
        ],
    )
