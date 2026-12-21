# openJiuwen 社区反馈候选

两段代码均在 Linux、Python 3.12.14、openjiuwen 0.1.22、Pydantic 2.13.4 实测。请分别保存为单独的 Python 文件，用两个新进程执行，避免导入缓存影响警告采集。无需业务工程、数据库、网络模型或密钥。提交前请先核对上游当前分支，以下仅描述已验证的固定版本。

```sh
python -m pip install "openjiuwen==0.1.22" "pydantic==2.13.4"
```

## 候选一 · 在条件边文档说明路由回调的会话作用域

**现象**　上游组件返回嵌套布尔值。路由回调用同一条点分路径查询时，局部读取缺值，全局读取返回实际的 False。若用普通真假判断，缺失校验结果和通过校验会落到同一分支。

```python
import asyncio
from importlib.metadata import version
from openjiuwen.core.workflow import (
    Workflow, WorkflowCard, WorkflowComponent, Start, End, create_workflow_session,
)

class Check(WorkflowComponent):
    async def invoke(self, inputs, session, context):
        return {"payload": {"blocked": False}}

def route(session):
    key = "check.payload.blocked"
    print("local:", repr(session.get_state(key)))
    print("global:", repr(session.get_global_state(key)))
    return "end"

async def main():
    print(version("openjiuwen"))
    wf = Workflow(card=WorkflowCard(id="probe", name="probe", version="1"))
    wf.set_start_comp("start", Start(), inputs_schema={"x": "${x}"})
    wf.add_workflow_comp("check", Check(), inputs_schema={"x": "${start.x}"})
    wf.add_connection("start", "check")
    wf.set_end_comp("end", End(), inputs_schema={"p": "${check.payload}"})
    wf.add_conditional_connection("check", route)
    result = await wf.invoke({"x": 1}, create_workflow_session())
    print(result.state)

asyncio.run(main())
```

**实测**　过滤框架 INFO 日志后为 `0.1.22`、`local: None`、`global: False`、`WorkflowExecutionState.COMPLETED`。此最小程序固定返回 end，便于同一次调用对照两种读取方式。业务使用见 [jiuwen.py](../backend/app/integrations/jiuwen.py) 的 route，仅当全局结果明确为 False 时允许进入通过分支。

**文档差异与预期**　该版本安装包 `openjiuwen/core/workflow/workflow.py` 的 `Workflow.add_conditional_connection` 文档描述了路由选择，但未说明回调会话中如何访问源组件返回值。`core/session/node.py` 对两种读取分别委托给 get 与 get_global。当前观测可由不同作用域解释，宜先作为文档澄清提交。期望用户能区分组件局部状态、已发布的上游输出与路径不存在。

**建议 PR**　在条件边路由示例注明回调参数 session 的有效作用域，给出上游嵌套字段读取示例，说明 False 与 None 语义。以 True、False、缺字段三组参数分别测试路由选择，保留局部状态隔离。

## 候选二 · Pydantic v2 的配置类和数组字段兼容性

**现象**　导入原生工具并调用带数组参数的 LocalFunction 时，功能正常，产生三处 PydanticDeprecatedSince20 警告。该例覆盖竞赛中批量方案及事件分析工具使用的数组输入。

```python
import warnings
from importlib.metadata import version

print(version("openjiuwen"), version("pydantic"))
with warnings.catch_warnings(record=True) as caught:
    warnings.simplefilter("always", DeprecationWarning)
    from openjiuwen.core.foundation.tool import tool

    def count(items: list) -> int:
        return len(items)

    schema = {"type": "object", "required": ["items"], "properties":
              {"items": {"type": "array", "items": {"type": "string"}}}}
    fn = tool(name="count_items", description="Count list entries",
              input_params=schema, auto_extract=False)(count)
    import asyncio
    print(asyncio.run(fn.invoke({"items": ["example"]})))
for w in caught:
    if "openjiuwen" in w.filename and issubclass(w.category, DeprecationWarning):
        print(w.filename, w.lineno, w.category.__name__, str(w.message))
```

**实测**　调用结果为 1。新进程捕获下列三条来自 openjiuwen 的警告。

|位置（相对 openjiuwen/core）|触发点|建议修改|
|---|---|---|
|common/clients/connector_pool.py 第 17 行|类式 Config|将原配置逐项迁移到 model_config 和 ConfigDict|
|common/clients/http_client.py 第 22 行|类式 Config|按同一口径迁移并验证默认值、校验与序列化行为|
|common/utils/schema_utils.py 第 460 行|构建数组 Field 时传入额外键 annotation|把数组元素类型交给动态模型的类型声明，Field 只保留约束，将纯 Schema 扩展放入 json_schema_extra|

**预期与验收**　同一例子正常返回，来自上述位置的弃用警告为零。补充数组元素类型、最短长度和嵌套对象校验回归，确认迁移后生成的 JSON Schema 和 LocalFunction 输入语义不变。避免全局屏蔽警告。本项目未修改本机 SDK 或提交上游 Issue、PR。
