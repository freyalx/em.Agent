"""Ordered SwarmFlow. The host supplies scoped evidence and validates each selection."""

from openjiuwen.agent_teams.workflow.engine.facade import agent

META = {
    "name": "decision-review-team",
    "description": "按课题、约束、方案、结论、证据逐项复核，任一交接失败就停止。",
}


async def run(args):
    results = {}
    for step in args["roles"]:
        result = await agent(step["instruction"], label=step["id"])
        if not result:
            break
        results[step["id"]] = result
    return results
