# 企业人机分工校验插件

用于客服分流、仓储审核和费用审批，在写入或执行前检查人工专办、指定复核、岗位容量、重复分工和比例冲突。它只返回检查结果，宿主负责身份、制度完整性、审批和执行。

## 独立运行

Python 3.11+，已验证 3.12。将本目录完整复制到空目录，在其中运行。基础 CLI 只需 Pydantic v2，无需应用、数据库或模型账号。

```sh
python -m pip install .
python -m plan_guard < examples/customer.json
python -m pip install ".[openjiuwen,test]"
python -m pytest -q
```

## openJiuwen LocalFunction

```python
import asyncio
import json
from pathlib import Path
from plan_guard import as_tool

data = json.loads(Path("examples/customer.json").read_text(encoding="utf8"))
tool = as_tool()
print(asyncio.run(tool.invoke(data)))
```

在异步宿主中直接 `await tool.invoke(data)`。完整结构见 [输入 Schema](schemas/input.json) 和 [输出 Schema](schemas/output.json)。[MIT 许可](LICENSE)。

## 输入输出

|输入|说明|
|---|---|
|model.roles / capacities|岗位 id 列表与非负整数编制映射|
|model.rules|按 task_type 声明 ai_allowed、human_only 及 ai_reviewer_id。接入方须明确提供完整任务清单和制度，缺省 ai_allowed 为真。|
|plan.task_allocations|任务、岗位 role_id、handler_type（human、hybrid、ai）及 0 到 1 的 ai_share|
|plan.role_capacities|覆盖模型编制。人工、混合及强制复核岗位须有可用容量。|
|plan.review_rules|reviewer_role_id、required 和 trigger，支持 all、ai_handled、任务名、ai_task 加冒号和任务名。|
|输出 valid / issues|布尔结果与逐项问题数组。CLI 通过返回 0，违规或格式错误返回 1。|

客服 customer.json 通过。warehouse.json 演示易碎品越权，approval.json 演示指定主管缺失，两者预期被拦截。把 approval 的 reviewer_role_id 改成 manager 可复查通过路径。

按 [Agentic Hub 资产规范](https://github.com/openJiuwen-ai/skillhub/blob/0d55ee969d2fa409b4322eace67252fdf9700ab6/docs/zh/5.%20%E5%BC%80%E5%8F%91%E6%8C%87%E5%8D%97/Agent%E8%B5%84%E4%BA%A7.md) 提供原生 manifest.json 和 skills/plan-guard。发布类型选插件，标识为 plan-guard。门户审核与安装由维护者完成。
