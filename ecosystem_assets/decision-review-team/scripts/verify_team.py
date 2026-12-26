"""Exercise the published SwarmFlow with a project-scoped, offline fixture."""

import asyncio
import json
from pathlib import Path

import yaml
from openjiuwen.agent_teams.workflow import AgentBackend, AgentResult, run_workflow
from openjiuwen.harness.skills.mount import split_skill_front_matter

ROOT = Path(__file__).resolve().parents[1]
ORDER = ["lead", "modeler", "planner", "writer", "auditor"]
RESOURCES = {
    "skills": {"policy-reader", "workload-quality", "paired-trial",
               "sandbox-bottleneck-advisor", "pilot-brief"},
    "tools": {"get_business_model", "list_experiments", "get_comparison",
              "get_evidence", "prepare_retest"},
}


def read(path):
    text = (ROOT / path).read_text(encoding="utf-8")
    if not text.strip():
        raise ValueError(f"空文件 {path}")
    return text


def load_steps():
    for name in ("workflow.md", "bind.md", "scripts/review.py", "LICENSE"):
        read(name)
    document = read("SKILL.md")
    meta, _ = split_skill_front_matter(document)
    assert meta["kind"] == "swarm-skill" and meta["name"] == "decision-review-team"
    roles = meta["roles"]
    deps = yaml.safe_load(read("dependencies.yaml"))
    assert [r["id"] for r in roles] == ORDER
    assert {f.stem for f in (ROOT / "roles").glob("*.md")} == set(ORDER)
    for kind, expected in RESOURCES.items():
        declared = deps[kind]
        assert len(declared) == len(expected)
        assert all(row["required"] is False for row in declared)
        assert {row["name"] for row in declared} == expected
        assert {item for role in roles for item in role[kind]} == expected

    steps = []
    for role, declared in zip(roles, deps["roles"], strict=True):
        rid = role["id"]
        path = f"roles/{rid}.md"
        assert f"({path})" in document
        body = read(path)
        resources = body.split("## Resources", 1)[1].split("```yaml", 1)[1].split("```", 1)[0]
        assert yaml.safe_load(resources) == declared == {k: role[k] for k in ("id", "skills", "tools")}
        for kind in RESOURCES:
            assert len(role[kind]) == len(set(role[kind]))
        criteria = body.split("## Success Criteria", 1)[1].split("## Boundary", 1)[0].strip()
        assert criteria and "## Output Schema" in body
        steps.append({"id": rid, "instruction": criteria})
    return steps


class ReviewBackend(AgentBackend):
    """Only the host supplies project authorization, scoped evidence and a model callback."""

    def __init__(self, steps, *, project_id, evidence, model):
        super().__init__()
        if not project_id or evidence["project_id"] != project_id:
            raise PermissionError("证据不属于授权项目")
        self.steps = steps
        self.evidence = evidence
        self.model = model
        self.calls = []
        self.delivered = {}

    async def run(self, prompt, opts, schema_json, *, call_key=None):
        step = self.steps[len(self.calls)]
        role = step["id"]
        assert prompt == step["instruction"] and opts["label"] == role
        self.calls.append(role)
        value = await self.model(role, prompt, self.evidence, dict(self.delivered))
        if not value:
            return AgentResult(text="")
        self.delivered[role] = value
        return AgentResult(text=json.dumps(value, ensure_ascii=False))


async def run_team(steps, backend):
    return await run_workflow(
        str(ROOT / "scripts/review.py"), args={"roles": steps}, backend=backend, cap=1
    )


async def verify():
    steps = load_steps()
    sample = json.loads(read("examples/sample_review_input.json"))
    fault = json.loads(read("examples/invalid_missing_planner.json"))
    assert list(sample["deliveries"]) == ORDER
    assert fault["empty_delivery"] == "planner"
    assert fault["expected_calls"] == ORDER[:3] and fault["expected_deliveries"] == ORDER[:2]
    for stop in (None, fault["empty_delivery"]):
        async def fixture(role, prompt, evidence, previous):
            assert evidence["id"] == "E1" and list(previous) == ORDER[:ORDER.index(role)]
            return None if role == stop else sample["deliveries"][role]

        backend = ReviewBackend(
            steps, project_id=sample["project_id"], evidence=sample["evidence"], model=fixture
        )
        result = await run_team(steps, backend)
        assert backend.calls == (fault["expected_calls"] if stop else ORDER)
        assert list(result) == list(backend.delivered) == (fault["expected_deliveries"] if stop else ORDER)
        assert {key: json.loads(value) for key, value in result.items()} == backend.delivered
        print(json.dumps({
            "engine": "SwarmFlow", "stop_at": stop, "calls": backend.calls,
            "delivered": list(result), "skills": 5, "tools": 5, "model_calls": 0,
        }))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("请使用未开启 -O 的 Python 运行自测")
    asyncio.run(verify())
