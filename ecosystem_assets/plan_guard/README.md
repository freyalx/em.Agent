# 企业人机分工校验插件

用于客服分流、仓储审核和费用审批，在写入或执行前检查人工专办、指定复核、岗位容量、重复分工和比例冲突。它只返回检查结果，宿主负责身份、制度完整性、审批和执行。

## 独立运行

Python 3.11+，建议 3.12。在本目录运行 CLI 只需要标准库，零第三方依赖，无需数据库、模型账号或网络。仅安装 CLI 可用 `python -m pip install .`。

```sh
python -m plan_guard < examples/customer.json
python -m plan_guard < examples/approval.json
```

正常返回 `valid=true` 且退出 0。违规或输入错误返回 `valid=false` 和 `issues`，退出 1。安装 Pydantic v2 后可使用 `CheckRequest` 模型校验接口。两种环境共用同一分工检查逻辑。

## DeepAgent 与单元测试

在导出的插件目录安装完整依赖后运行以下命令。`verify.py` 通过 `manifest.json` 加载和卸载工具。先检查调用是否成功（`success`），再看 `result.valid`。违规方案可以成功返回检查结果。

```sh
python -m pip install -r requirements.txt
python verify.py
python -m pip install ".[test]"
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

在异步宿主中直接 `await tool.invoke(data)`。完整结构见 [输入 Schema](schemas/input.json) 和 [输出 Schema](schemas/output.json)。[Apache 2.0 许可](LICENSE)。

## 输入输出

|输入|说明|
|---|---|
|model.roles / capacities|岗位 id 列表与非负整数编制映射|
|model.rules|按 task_type 声明 ai_allowed、human_only 及 ai_reviewer_id。接入方须明确提供完整任务清单和制度，缺省 ai_allowed 时只允许人工。未声明或漏分的任务均不通过。|
|plan.task_allocations|任务、岗位 role_id、handler_type（human、hybrid、ai）及 0 到 1 的 ai_share|
|plan.role_capacities|覆盖模型编制。人工、混合及强制复核岗位须有可用容量。|
|plan.review_rules|reviewer_role_id、required 和 trigger，支持 all、ai_handled、任务名、ai_task 加冒号和任务名。|
|输出 valid / issues|布尔结果与逐项问题数组。CLI 通过返回 0，违规或格式错误返回 1。|

客服 customer.json 通过。warehouse.json 演示易碎品越权，approval.json 演示指定主管缺失，两者预期被拦截。把 approval 的 reviewer_role_id 改成 manager 可复查通过路径。

按 [Agentic Hub 资产规范](https://github.com/openJiuwen-ai/skillhub/blob/0d55ee969d2fa409b4322eace67252fdf9700ab6/docs/zh/5.%20%E5%BC%80%E5%8F%91%E6%8C%87%E5%8D%97/Agent%E8%B5%84%E4%BA%A7.md) 提供原生 manifest.json 和 skills/plan-guard。发布类型选插件，标识为 plan-guard。门户审核与安装由维护者完成。
