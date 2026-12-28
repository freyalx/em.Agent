# 请在条件边路由示例中区分局部状态、上游 False 与字段缺失 None

英文标题　Clarify local state, upstream False, and missing None in conditional edge routing examples

[openJiuwen/agent-core](https://github.com/openJiuwen-ai/agent-core/issues) · [003 Competition feedback](https://github.com/openJiuwen-ai/.github/blob/main/.github/ISSUE_TEMPLATE/003-competition-feedback.yml) · 本地候选稿，待查重。新建时保留表单前缀 `[Competition Feedback]: `，以下按表单字段填写。

## Device Type

Linux(X86)

## Operating System Version

Ubuntu 20.04.6 LTS，x86_64

## Browser

不涉及浏览器，使用 Python 脚本复现。

## Project Version

openjiuwen 0.1.22、0.1.23.post1、develop @ bd052589。Python 3.12.14，Pydantic 2.13.4。

## Problem Description

[中文 Workflow API 文档中的条件边示例](https://github.com/openJiuwen-ai/agent-core/blob/bd052589218f8eb92ba883f295146d85f3c400b0/docs/zh/2.开发指南/API文档/openjiuwen.core/workflow/workflow.md#L244-L270)已演示 `session.get_global_state("start.query")`。在为方案设计审批路由时，我们还需要区分局部状态中没有该字段、上游输出明确为 `False` 和上游未提供校验结果这三种情况。

**复现步骤**　准备安装了对应版本的独立 Python 环境，将下面的代码保存为 `I1_repro.py`，执行 `python I1_repro.py`。每个版本使用新进程。示例在上游返回嵌套布尔值，回调固定返回 `end` 以观察读值，不实际执行审批。仅重定向 SDK 的标准输出日志，三个值和工作流状态均来自本次运行。

```python
import asyncio
from contextlib import redirect_stdout
from io import StringIO

with redirect_stdout(StringIO()):
    from openjiuwen.core.workflow import (
        End, Start, Workflow, WorkflowCard, WorkflowComponent,
        create_workflow_session,
    )

class Check(WorkflowComponent):
    async def invoke(self, inputs, session, context):
        return {"payload": {"blocked": False}}

async def main():
    observed = {}

    def route(session):
        key = "check.payload.blocked"
        observed["local"] = session.get_state(key)
        observed["global"] = session.get_global_state(key)
        observed["missing"] = session.get_global_state("check.payload.absent")
        return "end"

    wf = Workflow(card=WorkflowCard(id="probe", name="probe", version="1"))
    wf.set_start_comp("start", Start(), inputs_schema={"x": "${x}"})
    wf.add_workflow_comp("check", Check(), inputs_schema={"x": "${start.x}"})
    wf.add_connection("start", "check")
    wf.set_end_comp("end", End(), inputs_schema={"p": "${check.payload}"})
    wf.add_conditional_connection("check", route)
    result = await wf.invoke({"x": 1}, create_workflow_session())
    return observed, result.state.name

with redirect_stdout(StringIO()):
    values, state = asyncio.run(main())
for name, value in values.items():
    print(name + ":", repr(value))
print(state)
```

**三个版本的实际输出**

```text
local: None
global: False
missing: None
COMPLETED
```

| openjiuwen | 同一路径的局部读取 | 同一路径的全局读取 | 缺失路径的全局读取 | 工作流 |
|---|---|---|---|---|
| 0.1.22 | `local: None` | `global: False` | `missing: None` | `COMPLETED` |
| 0.1.23.post1 | `local: None` | `global: False` | `missing: None` | `COMPLETED` |
| develop @ bd052589 | `local: None` | `global: False` | `missing: None` | `COMPLETED` |

**影响与预期**　对 `check.payload.blocked` 使用 `get_state` 得到 `None`，使用 `get_global_state` 得到 `False`。若使用 `if not blocked` 决定是否放行，缺失结果和明确未阻断会走同一分支。希望示例说明两种读取的作用域，并展示如何处理上游缺值。现有观察支持改进文档，未发现工作流自身错误放行的证据。

## Improvement & Fix Suggestions

在 `add_conditional_connection` 的路由示例旁补一个布尔校验场景。先通过 `session.get_global_state("check.payload.blocked")` 读取已发布的上游结果，再按下表选择目标。分支名称由使用方定义。

| 条件 | 建议目标 | 含义 |
|---|---|---|
| `blocked is False` | `accept` | 明确未阻断，可继续后续审批 |
| `blocked is True` | `reject` | 明确阻断 |
| `blocked is None` 或类型不符 | `review` | 缺少有效校验结果，交由人工核对 |

建议为三类输入各加一条示例断言，确保缺值不会走 `accept`。[PR #3187](https://github.com/openJiuwen-ai/agent-core/pull/3187) 讨论全局写入的可见时机，本反馈关注路由回调的读取范围及缺值判断。

## Please Rate Your Current Experience

[由实际提交人填写 1-5 体验评分]

## User Role

选填，由实际提交人按本人角色选择。

---

# LocalFunction 数组入参经 SchemaUtils 转换时 Field(annotation=...) 触发 PydanticDeprecatedSince20

英文标题　SchemaUtils passes extra annotation kwarg to Field() for LocalFunction array inputs, triggering PydanticDeprecatedSince20

[openJiuwen/agent-core](https://github.com/openJiuwen-ai/agent-core/issues) · [001 Bug report](https://github.com/openJiuwen-ai/.github/blob/main/.github/ISSUE_TEMPLATE/001-bug-report.yml) · 本地候选稿，待查重。新建时保留表单前缀 `[Bug]: `，以下按表单字段填写。

## Checklist

以下三项留给实际提交人在提交当天确认。

- [ ] 已检索开放和关闭的 Issue 及相关 PR，尚无针对数组字段问题的有效解决方案。
- [ ] 已在届时最新版本确认该问题仍存在。
- [ ] 已核对必要的环境信息、独立运行的最小复现和完整警告输出。

## 🐞 Detailed Description of the Problem

将字符串数组作为 `LocalFunction` 工具入参时，[SchemaUtils 构建数组字段的代码](https://github.com/openJiuwen-ai/agent-core/blob/bd052589218f8eb92ba883f295146d85f3c400b0/openjiuwen/core/common/utils/schema_utils.py#L455-L461) 把 `annotation` 加入 `field_kwargs`，随后调用 `Field(**field_kwargs)`。在 `develop @ bd052589`，第 461 行仍会触发 `PydanticDeprecatedSince20`。

**最小复现**　将下列代码保存为 `I2_repro.py`，在装有对应 SDK 的环境用新进程运行 `python I2_repro.py`。输入是一个只含一项的字符串数组。脚本记录来自 openjiuwen 的目标弃用警告，将本地安装前缀替换为 `<site-packages>`，不需要业务工程、网络模型或密钥。

```python
import asyncio
import warnings
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from pydantic.warnings import PydanticDeprecatedSince20

def count(items: list) -> int:
    return len(items)

with redirect_stdout(StringIO()), warnings.catch_warnings(record=True) as caught:
    warnings.simplefilter("always", PydanticDeprecatedSince20)
    from openjiuwen.core.foundation.tool import tool

    schema = {"type": "object", "required": ["items"], "properties":
              {"items": {"type": "array", "items": {"type": "string"}}}}
    fn = tool(name="count_items", description="Count list entries",
              input_params=schema, auto_extract=False)(count)
    result = asyncio.run(fn.invoke({"items": ["example"]}))

print(result)
for w in caught:
    path = Path(w.filename).as_posix()
    if "/openjiuwen/" in path and issubclass(w.category, PydanticDeprecatedSince20):
        relative = path.rsplit("/openjiuwen/", 1)[1]
        print(f"<site-packages>/openjiuwen/{relative}:{w.lineno}",
              w.category.__name__, str(w.message))
```

**开发分支实际输出**　调用返回 `1`，进程退出码为 0，未发生异常或崩溃，因此没有异常堆栈。该版本只捕获到一条目标警告。

```text
1
<site-packages>/openjiuwen/core/common/utils/schema_utils.py:461 PydanticDeprecatedSince20 Using extra keyword arguments on `Field` is deprecated and will be removed. Use `json_schema_extra` instead. (Extra keys: 'annotation'). Deprecated in Pydantic V2.0 to be removed in V3.0. See Pydantic V2 Migration Guide at https://errors.pydantic.dev/2.13/migration/
```

**预期与影响**　保留数组入参的类型、元素校验及长度约束，返回值仍为 `1`，且不产生上述弃用警告。将弃用警告视为错误的严格检查可能因此失败。警告明确提及 Pydantic v3 将移除此用法，存在后续升级风险。

## Detailed Environment Information Description

Ubuntu 20.04.6 LTS，Linux x86_64，Python 3.12.14，Pydantic 2.13.4。使用 CPU 上的本地工具调用，无需 GPU、浏览器、模型服务或外部数据库。每个版本使用独立 Python 环境和新进程。

## Additional Information

**去重说明**　发行版还会在 `connector_pool.py` 和 `http_client.py` 产生两条客户端配置类的弃用警告。上游 [Issue #3728](https://github.com/openJiuwen-ai/agent-core/issues/3728) 对应的 [PR #3753](https://github.com/openJiuwen-ai/agent-core/pull/3753) 已合入 `develop`，本次源码复测也确认这两条消失。此处仅记录版本差异，无需重复修复。当前请求仅涉及 `openjiuwen/core/common/utils/schema_utils.py#L455-L461` 的数组字段构造。

建议通过动态模型的类型声明传递数组元素类型，让 `Field` 只接收支持的约束和元数据。可在回归测试中同时核对合法数组的返回值、错误元素和长度约束、生成的 JSON Schema 及目标警告数。

## Version Information

| openjiuwen | 返回值 | 目标警告数 | 实测位置 |
|---|---|---:|---|
| 0.1.22 | `1` | 3 | `connector_pool.py:17`、`http_client.py:22`、`schema_utils.py:460` |
| 0.1.23.post1 | `1` | 3 | `connector_pool.py:17`、`http_client.py:22`、`schema_utils.py:460` |
| develop @ bd052589 | `1` | 1 | `schema_utils.py:461` |

**0.1.22 与 0.1.23.post1 的相同输出**

```text
1
<site-packages>/openjiuwen/core/common/clients/connector_pool.py:17 PydanticDeprecatedSince20 Support for class-based `config` is deprecated, use ConfigDict instead. Deprecated in Pydantic V2.0 to be removed in V3.0. See Pydantic V2 Migration Guide at https://errors.pydantic.dev/2.13/migration/
<site-packages>/openjiuwen/core/common/clients/http_client.py:22 PydanticDeprecatedSince20 Support for class-based `config` is deprecated, use ConfigDict instead. Deprecated in Pydantic V2.0 to be removed in V3.0. See Pydantic V2 Migration Guide at https://errors.pydantic.dev/2.13/migration/
<site-packages>/openjiuwen/core/common/utils/schema_utils.py:460 PydanticDeprecatedSince20 Using extra keyword arguments on `Field` is deprecated and will be removed. Use `json_schema_extra` instead. (Extra keys: 'annotation'). Deprecated in Pydantic V2.0 to be removed in V3.0. See Pydantic V2 Migration Guide at https://errors.pydantic.dev/2.13/migration/
```
