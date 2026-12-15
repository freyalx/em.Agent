from types import SimpleNamespace

from app.modules.plans.schemas import PlanConfig, ReviewRule
from app.modules.plans.service import _freeze_issues


def test_ai_only_review_requires_the_designated_reviewer():
    model = SimpleNamespace(
        roles=[{"id": "staff"}, {"id": "auditor"}],
        capacities={"staff": 3, "auditor": 1},
        rules=[{"task_type": "申请", "ai_allowed": True, "ai_reviewer_id": "auditor"}],
    )
    config = PlanConfig.model_validate(
        {
            "task_allocations": [
                {"task_type": "申请", "role_id": "staff", "handler_type": "human"}
            ]
        }
    )
    assert not _freeze_issues(config, model)
    task = config.task_allocations[0]
    task.handler_type, task.ai_share = "hybrid", 0.5
    assert _freeze_issues(config, model)
    rule = ReviewRule(name="复核", trigger="ai_task:申请", reviewer_role_id="staff")
    config.review_rules.append(rule)
    assert _freeze_issues(config, model)
    rule.reviewer_role_id = "auditor"
    assert not _freeze_issues(config, model)
    rule.required = False
    assert _freeze_issues(config, model)
