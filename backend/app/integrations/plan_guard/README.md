# 业务方案校验工具

输入岗位、人数、权限和分工方案，检查人手是否可用、AI 是否越权、是否缺少指定复核人。适合客服、仓储、审批等流程。工具只读，无数据库和模型依赖，不会修改方案、发起实验或替人审批。

## 独立使用

将整个 plan_guard 文件夹复制到空目录，进入它的上一级目录。使用 Python 3.12，安装 `pydantic>=2.10,<3`。下列命令可在 PowerShell 运行。

```powershell
$env:PYTHONUTF8 = "1"
python -m pip install "pydantic>=2.10,<3"
python -c "from pathlib import Path; from plan_guard import check_plan; import json; print(check_plan(**json.loads(Path('plan_guard/customer.json').read_text(encoding='utf8'))))"
```

Linux 或 macOS 下也可以执行 `python -m plan_guard < plan_guard/warehouse.json`。命令行以 0 表示通过，以 1 表示未通过或输入错误。

## 在 openJiuwen 调用

安装 `openjiuwen==0.1.22` 后，在同一目录运行以下 Python 代码。返回一个可直接给工作流使用的 LocalFunction。

```python
import asyncio, json
from pathlib import Path
from plan_guard import as_tool

payload = json.loads(Path("plan_guard/customer.json").read_text(encoding="utf8"))
print(asyncio.run(as_tool().invoke(payload)))
```

## 输入与结果

| 字段 | 含义 |
|---|---|
| model.roles / capacities | 岗位 id 列表与各岗位可同时工作的最大人数 |
| model.rules | 每类任务的 task_type、能否使用 AI、是否仅限人工、AI 经手后必须复核的岗位 ai_reviewer_id |
| plan.task_allocations | 任务、human / ai / hybrid 分工、接手岗位和 0 到 1 的 ai_share |
| plan.role_capacities | 可选。覆盖模型中同名岗位的人数 |
| plan.review_rules | 复核岗位、是否启用与触发条件。all 为全部，ai_handled 为 AI 经手，ai_task:任务名 为特定 AI 任务，也可使用任务名 |

返回 valid 和 issues。customer.json 应通过，删除复核规则会报告缺少指定复核人。warehouse.json 应报告易碎品清点仅允许人工处理。结构错误在 Python 中抛出 Pydantic ValidationError。完整输入定义可从 `CheckRequest.model_json_schema()` 获取。

此工具检查输入中的明确规则。制度原文的真实性、业务效果和未建模的限制仍需人工核实。工具没有访问文档、系统账号或文件路径的能力。
