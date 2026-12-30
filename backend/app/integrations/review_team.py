"""Run the same local Swarm Skill shipped to reviewers, using only the user's model."""

import asyncio
from pathlib import Path
from time import monotonic

from app.integrations.llm.client import ModelUnavailable
from openjiuwen.agent_teams.workflow import AgentBackend, AgentResult, run_workflow
from openjiuwen.harness.skills.mount import split_skill_front_matter

TEAM = Path(__file__).resolve().parents[3] / "ecosystem_assets" / "decision-review-team"


def run_review(roles, execute, progress, budget):
    meta, _ = split_skill_front_matter((TEAM / "SKILL.md").read_text(encoding="utf8"))
    ids = [r[0] for r in roles]
    if meta["kind"] != "swarm-skill" or [r["id"] for r in meta["roles"]] != ids:
        raise ModelUnavailable("团队技能与当前角色清单不一致，暂停评审")
    tasks = []
    for role in meta["roles"]:
        content = (TEAM / "roles" / (role["id"] + ".md")).read_text(encoding="utf8")
        criteria = (
            content.split("## Success Criteria", 1)[1]
            .split("## Boundary", 1)[0]
            .strip()
        )
        tasks.append({"id": role["id"], "instruction": criteria})

    failure = None

    class ReviewBackend(AgentBackend):
        async def run(self, prompt, opts, schema_json, *, call_key=None):
            nonlocal failure
            if failure:
                return AgentResult(text="")
            i = len(budget.calls)
            if i >= len(tasks) or prompt != tasks[i]["instruction"]:
                raise ModelUnavailable("角色交接顺序不符，停止评审")
            label = roles[i][1]
            progress(label, "llm", "running", None, "")
            start = monotonic()
            try:
                summary = execute(i, prompt)
            except Exception as error:  # noqa: BLE001 - re-raise after SwarmFlow stops dispatching
                failure = error
                progress(
                    label,
                    "llm",
                    "failed",
                    round(1000 * (monotonic() - start)),
                    "未交付有效结果",
                )
                return AgentResult(text="")
            tokens = budget.calls[i]["tokens"]
            if tokens is not None:
                self.budget.add(tokens)
                if self.workflow_budget is not None:
                    self.workflow_budget.add(tokens)
            progress(label, "llm", "done", round(1000 * (monotonic() - start)), summary)
            return AgentResult(text=summary, tokens=tokens or 0)

    result = asyncio.run(
        run_workflow(
            str(TEAM / "scripts" / "review.py"),
            args={"roles": tasks},
            backend=ReviewBackend(),
            cap=1,
        )
    )
    if failure:
        raise failure
    if list(result) != ids or len(budget.calls) != len(ids):
        raise ModelUnavailable("团队交接不完整，停止评审")
    return {"skill": meta["name"], "version": meta["version"], "engine": "SwarmFlow"}
