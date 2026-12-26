"""Exercise exported skills in fresh processes from the unpacked review bundle."""

import argparse
import asyncio
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from openjiuwen.core.runner import Runner
from openjiuwen.core.sys_operation import (
    LocalWorkConfig,
    OperationMode,
    SysOperationCard,
)
from openjiuwen.harness.skills.mount import (
    SkillResourceValidator,
    split_skill_front_matter,
)

ROOT = Path(__file__).resolve().parent


def exercise(directory):
    advisor = directory.name == "sandbox-bottleneck-advisor"
    if advisor:
        data = json.loads(
            (directory / "examples/warehouse_comparison.json").read_text(
                encoding="utf8"
            )
        )
        invalid = json.loads(
            (directory / "examples/invalid_mismatch.json").read_text(encoding="utf8")
        )
    else:
        data, invalid = [
            json.loads((directory / f"examples/{k}.json").read_text(encoding="utf8"))
            for k in ("valid", "invalid")
        ]

    def invoke(value, reject=False):
        cmd = ["-m", "sandbox_bottleneck_advisor"] if advisor else ["scripts/run.py"]
        result = subprocess.run(
            [sys.executable, "-E", "-B", *cmd],
            cwd=directory,
            input=json.dumps(value),
            capture_output=True,
            encoding="utf8",
            timeout=30,
            check=False,
        )
        if reject:
            if result.returncode != 1 or "来单" not in json.loads(result.stderr)["error"]:
                raise ValueError("没有按预期拒绝来单不一致的样例")
            return None
        result.check_returncode()
        return json.loads(result.stdout)

    yes = invoke(data)
    no = invoke(invalid, advisor)
    match directory.name:
        case "policy-reader":
            assert (
                yes["rules"][0]["ai_allowed"]
                and not no["rules"][0]["ai_allowed"]
                and no["unresolved"]
            )
        case "workload-quality":
            assert yes["duration_minutes"] == 60 and no is None
        case "paired-trial":
            assert yes["runs"] == 2 and not no["valid"] and no["runs"] == 0
        case "sandbox-bottleneck-advisor":
            assert any(r["suggested_retest"] for r in yes["key_findings"])
        case "pilot-brief":
            assert yes["decision"] == "pilot_candidate" and no["decision"] == "hold"
        case _:
            raise ValueError("未知技能")
    print(
        json.dumps({"skill": directory.name, "valid": True, "negative_checked": True})
    )
    return yes


async def verify():
    uid = "local-" + uuid4().hex
    Runner.resource_mgr.add_sys_operation(
        SysOperationCard(
            id=uid,
            mode=OperationMode.LOCAL,
            work_config=LocalWorkConfig(work_dir=str(ROOT)),
        )
    )
    try:
        op = Runner.resource_mgr.get_sys_operation(uid)
        team = ROOT / "团队技能/decision-review-team"
        meta, _ = split_skill_front_matter(
            (team / "SKILL.md").read_text(encoding="utf8")
        )
        skills = {k for role in meta["roles"] for k in role["skills"]}
        assert len(skills) == 5
        for name in sorted(skills):
            folder = ROOT / "技能" / name
            await SkillResourceValidator(name, folder).validate(op)
            exercise(folder)
    finally:
        Runner.resource_mgr.remove_sys_operation(uid)


async def verify_install(workspace):
    """Import real assets into an empty local host and drive their installed entry points."""
    from jiuwenswarm.server.runtime.skill.skill_manager import SkillManager
    from openjiuwen.agent_teams.workflow import AgentBackend, AgentResult, run_workflow

    team = ROOT / "团队技能/decision-review-team"
    sources = sorted((ROOT / "技能").iterdir()) + [team]
    manager = SkillManager(workspace_dir=str(workspace))
    for source in sources:
        result = await manager.handle_skills_import_local({"path": str(source)})
        if not result["success"]:
            raise RuntimeError(result.get("detail", source.name))
    print(json.dumps({"imported": [source.name for source in sources]}))
    # Reconstruct the host so neither in-memory state nor paths to the original
    # package can satisfy the check.
    manager = SkillManager(workspace_dir=str(workspace))
    installed = {}
    for source in sources:
        meta = await manager.handle_skills_get({"name": source.name})
        file = Path(meta["file_path"]).resolve()
        directory = file.parent if file.is_file() else file
        assert directory.is_relative_to(workspace)
        assert (directory / "SKILL.md").is_file()
        installed[source.name] = directory
    assert meta["kind"] == "swarm-skill"
    print(json.dumps({"reloaded": sorted(installed), "kind": meta["kind"]}))
    team_root = installed[team.name]
    roles = {role["id"]: role for role in meta["roles"]}
    assert list(roles) == ["lead", "modeler", "planner", "writer", "auditor"]
    steps = []
    for rid in roles:
        body = (team_root / "roles" / (rid + ".md")).read_text(encoding="utf8")
        instruction = (
            body.split("## Success Criteria", 1)[1].split("## Boundary", 1)[0].strip()
        )
        steps.append({"id": rid, "instruction": instruction})

    class LocalChecks(AgentBackend):
        """No model. Run the samples of each capability assigned to each role."""

        def __init__(self, stop=None):
            super().__init__()
            self.stop = stop
            self.calls = []
            self.completed = []
            self.executed = set()

        async def run(self, prompt, opts, schema_json, *, call_key=None):
            expected = steps[len(self.completed)]
            assert prompt == expected["instruction"]
            key = expected["id"]
            self.calls.append(key)
            if key == self.stop:
                return AgentResult(text="")
            for skill in roles[key]["skills"]:
                assert exercise(installed[skill]) is not None
                self.executed.add(skill)
            self.completed.append(key)
            return AgentResult(text=json.dumps(self.completed))

    for stop in (None, "planner"):
        backend = LocalChecks(stop)
        result = await run_workflow(
            str(team_root / "scripts/review.py"),
            args={"roles": steps},
            backend=backend,
            cap=1,
        )
        expected = list(roles)[:2] if stop else list(roles)
        assert list(result) == backend.completed == expected
        assert backend.calls == (list(roles)[:3] if stop else list(roles))
        if not stop:
            assert backend.executed == set(installed) - {team.name}
        print(
            json.dumps(
                {
                    "host": "SkillManager",
                    "type": meta["skill_type"],
                    "installed": sorted(installed),
                    "engine": "SwarmFlow",
                    "fixture_roles": expected,
                    "calls": backend.calls,
                    "stop_at": stop,
                    "model_calls": 0,
                }
            )
        )


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("请使用未开启 -O 的 Python 运行自测")
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--swarm",
        action="store_true",
        help="用已安装的 JiuwenSwarm 在临时目录中导入并复查",
    )
    if parser.parse_args().swarm:
        with TemporaryDirectory() as root:
            asyncio.run(verify_install(Path(root).resolve()))
    else:
        asyncio.run(verify())
