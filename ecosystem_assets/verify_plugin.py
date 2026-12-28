"""Exercise the actual tools bound by DeepAgent in an isolated local session."""

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from jsonschema import Draft202012Validator
from openjiuwen.core.runner import Runner
from openjiuwen.core.session.agent import create_agent_session
from openjiuwen.core.single_agent.schema.agent_card import AgentCard
from openjiuwen.core.sys_operation import (
    LocalWorkConfig,
    OperationMode,
    SysOperationCard,
)
from openjiuwen.harness.deep_agent import DeepAgent
from openjiuwen.harness.rails.skills.skill_use_rail import SkillUseRail
from openjiuwen.harness.schema.config import DeepAgentConfig
from openjiuwen.harness.workspace.workspace import Workspace


async def verify(agent, root):
    cases = json.loads((root / "cases.json").read_text(encoding="utf8"))
    envelope = json.loads((root / "schemas/output_envelope.json").read_text(encoding="utf8"))
    Draft202012Validator.check_schema(envelope)
    output_validator = Draft202012Validator(envelope)
    package = await agent.load_plugin(str(root))
    session = create_agent_session(
        session_id=uuid4().hex, card=agent.card, close_stream_on_post_run=False
    )
    try:
        await session.pre_run(inputs={"query": "离线工具验收"})
        seen = set()
        for ref in package.refs:
            if ref.kind.value != "tool":
                continue
            instance = Runner.resource_mgr.get_tool(ref.identity, session=session)
            name = instance.card.name
            if name in seen:
                raise RuntimeError(f"重复工具 {name}")
            seen.add(name)
            Draft202012Validator.check_schema(instance.card.input_params)
            input_validator = Draft202012Validator(instance.card.input_params)
            failure = await instance.invoke({}, session=session)
            output_validator.validate(failure)
            if failure["success"] is not False:
                raise RuntimeError(f"{name} 缺少必填字段仍返回成功")
            for idx, example in enumerate(cases[name]["cases"]):
                input_validator.validate(example["input"])
                output = await instance.invoke(example["input"], session=session)
                output_validator.validate(output)
                result = output
                for part in example["path"]:
                    result = result[part]
                if result != example["expected"] or type(result) is not type(example["expected"]):
                    raise RuntimeError(f"{name} case {idx} unexpected result {result}")
                print(
                    json.dumps(
                        {
                            "tool": name,
                            "case": idx,
                            "success": output["success"],
                            "checked": result,
                            "runtime": "DeepAgent",
                        },
                        ensure_ascii=False,
                    )
                )
        if seen != cases.keys():
            raise RuntimeError("实际加载的工具与验收样例不一致")
    finally:
        await session.post_run()
        removed = await agent.unload_extension(package)
        if len(removed) != len(package.refs):
            raise RuntimeError("插件卸载不完整")


async def run():
    root = Path(__file__).resolve().parent
    key = "check-" + uuid4().hex
    with TemporaryDirectory() as tmp:
        agent = DeepAgent(
            AgentCard(id=key, name="offline-check", description="本地工具验收")
        )
        Runner.resource_mgr.add_sys_operation(
            SysOperationCard(
                id=key,
                mode=OperationMode.LOCAL,
                work_config=LocalWorkConfig(work_dir=tmp),
            )
        )
        try:
            agent.configure(
                DeepAgentConfig(
                    workspace=Workspace(root_path=str(Path(tmp) / "workspace")),
                    sys_operation=Runner.resource_mgr.get_sys_operation(key),
                    language="cn",
                    auto_create_workspace=True,
                    enable_task_loop=False,
                    enable_skill_discovery=True,
                    rails=[
                        SkillUseRail(
                            skills_dir=[], skill_mode="all", include_tools=False
                        )
                    ],
                )
            )
            await agent.ensure_initialized()
            await verify(agent, root)
        finally:
            Runner.resource_mgr.remove_sys_operation(key)


if __name__ == "__main__":
    asyncio.run(run())
