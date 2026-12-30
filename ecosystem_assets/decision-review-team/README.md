# 业务决策复核团队

用五个角色核对同一项目的方案、业务约束和运行证据。适用于排班调整、自动分流或流程优化前的对照复核。团队只读，不启动实验、不批准部署。

## 本目录自测

使用 Python 3.12。自测使用真实 openJiuwen SwarmFlow 引擎和固定输入，不需要模型服务、业务数据库或其他资产。

```sh
python -m pip install -r requirements.txt
python scripts/verify_team.py
```

[正常样例](examples/sample_review_input.json) 包含项目范围、合成证据与五份固定交付物。[异常样例](examples/invalid_missing_planner.json) 让 planner 返回空值。命令校对所有文件与名称，运行 [review.py](scripts/review.py) 两次并输出两条 JSON。正常时 `calls` 与 `delivered` 均为五个角色。异常时只调用前三位，只有前两位交付。两次 `model_calls` 均为 0。

## 角色与依赖

[SKILL.md](SKILL.md) 定义顺序与分工，[dependencies.yaml](dependencies.yaml) 声明可选资源与角色绑定。下表路径相对整套导出目录。单独获取时按名称取用整个目录，保留目录名和对应版本。

| 角色与交付物 | 可选技能目录 | 可选的 C1 工具 |
|---|---|---|
| [lead](roles/lead.md) 确认项目、基线与指标 | S3 `技能/paired-trial` | `list_experiments` |
| [modeler](roles/modeler.md) 核实制度和负荷 | S1 `技能/policy-reader`、S2 `技能/workload-quality` | `get_business_model` |
| [planner](roles/planner.md) 核实同批对照、定位瓶颈 | S3 `技能/paired-trial`、S4 `技能/sandbox-bottleneck-advisor` | `get_comparison`、`prepare_retest` |
| [writer](roles/writer.md) 写出有依据的结论与限制 | S5 `技能/pilot-brief` | `get_evidence` |
| [auditor](roles/auditor.md) 独立核对并决定退回位置 | S3 `技能/paired-trial`、S2 `技能/workload-quality` | `get_business_model`、`get_comparison`、`get_evidence` |

连接器位于 `连接器/decision-connector`。缺少技能或连接器时，宿主可提供经授权、同口径的脱敏资料。缺少关键依据时停止交接。流程、退回规则和验收要求见 [workflow.md](workflow.md)，权限、预算、超时和失败处理见 [bind.md](bind.md)。

## 接入宿主

在本目录运行以下示例。`ReviewBackend` 实现 `AgentBackend`，按顺序向回调传入角色、验收要求、授权范围内的证据和已提交结果。这里用离线函数代替模型服务。

```python
import asyncio
import json
from pathlib import Path
from scripts.verify_team import ReviewBackend, load_steps, run_team

sample = json.loads(Path("examples/sample_review_input.json").read_text(encoding="utf8"))

async def local_model(role, instruction, evidence, previous):
    return sample["deliveries"][role]

steps = load_steps()
backend = ReviewBackend(steps, project_id="demo", evidence=sample["evidence"], model=local_model)
result = asyncio.run(run_team(steps, backend))
print(list(result))
```

接入业务时从已认证会话取得授权项目，先过滤和复算证据，再创建后端。不要直接信任输入里的项目编号。将 `local_model` 换成宿主授权的异步模型适配器，按每个角色的 Output Schema 校验交付并限制能读取的字段。每次只执行一个角色，最多五次请求，默认总时限 120 秒，计量、预算和权限由宿主执行。空值会阻断后续步骤，退回意见与重试次数由宿主处理。

在完整 JiuwenSwarm 宿主中，可从导出根目录执行 `python verify_skills.py --swarm` 检查团队与五个技能的安装、重载和交接。该项需要能导入 `jiuwenswarm.server.runtime.skill.skill_manager.SkillManager` 的环境，适配 openjiuwen 0.1.22 的发行包为 `workswarm==0.2.10`。

采用 [Apache 2.0 许可证](LICENSE)。
