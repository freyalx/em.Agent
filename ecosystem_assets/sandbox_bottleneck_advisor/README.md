# 仿真瓶颈与受控复验专家技能

用于含队列、审批或人机协作事件的仿真系统。对比同一输入快照的方案，识别加大 AI 分流后等待上升、操作增多、提速与成本目标分离等现象。提供单字段复验建议，不写入或调度任务。

若参照方案提供解决率，解决率缺失或更低的候选只展示测量值，不进入目标推荐。未提供参照解决率时，只能按给出的指标排序。

## 独立运行

Python 3.11+，已验证 3.12。将本目录完整复制到空目录，在其中运行。基础 CLI 只需 Pydantic v2，无需应用、数据库或模型账号。

```sh
python -m pip install .
python -m sandbox_bottleneck_advisor < examples/warehouse_comparison.json
python -m sandbox_bottleneck_advisor < examples/support_comparison.json
python -m sandbox_bottleneck_advisor < examples/invalid_mismatch.json
python -m pip install ".[openjiuwen,test]"
python -m pytest -q
```

仓储和门店正常示例均退出 0，输出 `key_findings` 和 `evidence_bank`。仓储示例给出复核岗位从 1 人增至 2 人的复验建议。异常示例只将门店首组设备诊断来单从 80 改为 81，造成同批来单不一致，预期退出 1，标准错误输出含 `error` 的 JSON，不给出推荐。

在本目录安装上述可选依赖后，单独运行 `pytest -q`。测试覆盖输入输出 Schema、CLI、异常拒绝、成本核对、单因素复验和 LocalFunction 调用。

## openJiuwen LocalFunction

```python
import asyncio
import json
from pathlib import Path
from sandbox_bottleneck_advisor import as_tool
from sandbox_bottleneck_advisor.contract import Comparison

data = json.loads(Path("examples/warehouse_comparison.json").read_text(encoding="utf8"))
data = Comparison.model_validate(data, strict=True).model_dump()
tool = as_tool()
print(asyncio.run(tool.invoke(data)))
```

在异步宿主中直接 `await tool.invoke(data)`。完整结构见 [输入 Schema](schemas/input.json) 和 [输出 Schema](schemas/output.json)。[Apache 2.0 许可](LICENSE)。

## 输入输出

|输入|说明|
|---|---|
|seed、model|随机种子，模型含 rules 与 capacities。|
|runs[]|同快照、同统计范围、同币种的已完成运行。run_id 唯一，plan_version_id 指向原方案，至多一个 is_baseline。|
|config、metrics|定版配置含岗位、分流和复核规则。指标为 metric_key、value、unit 数组，缺数传 null。|
|events|按任务归并的来单 arrivals 和 AI 分流 routed，人工操作 manual、handoff、review、other，human_minutes、human_cost、ai_charge 和可选 task_id。回放缺失传 null。|
|stages、staffing|按环节汇总的等待分钟，review 项仅计复核。整班预算 shift_budget 和整班工资 shift_payroll，缺失可传 null。|
|allocation_actuals、human_ops_breakdown|目标与实际分流、操作四项拆解及 verified 对账结果。|
|cost_perspectives|实际工时运营成本、整班预算、相对基线释放工时。释放工时不等于工资节省。|
|key_findings、decision_matrix|观测与待验假设分列。suggested_retest 为空或仅含一个 single_change，需人工确认。按不同目标推荐，复核等待只比较实际分流至 AI 的方案。|
|evidence_bank|本次调用内 E 编号映射，comparison 为运行汇总，events.jsonl 为调用方提供的事件聚合。|

集成其他仿真系统时先转换字段。可用 aggregate_events(events) 汇总含 task_id、task_type、event_type、actor_type、human_ops、work_minutes、human_cost、ai_cost 属性的事件对象，按 task_created、ai_processed、human_processed、review_completed 口径统计。宿主负责核实同一快照、原始日志来源与指标单位。对非可信数据先调用 Comparison.model_validate，再将 model_dump() 传给工具。

两个脱敏案例均用 AgentSociety 2.9.3 运行产生，非生产业务。仓储 96 单普通、24 单易碎，种子 42。门店 80 单设备诊断、15 单权限变更，种子 17。两者分别比较全人工、全量和部分预审。按 [Agentic Hub 资产规范](https://github.com/openJiuwen-ai/skillhub/blob/0d55ee969d2fa409b4322eace67252fdf9700ab6/docs/zh/5.%20%E5%BC%80%E5%8F%91%E6%8C%87%E5%8D%97/Agent%E8%B5%84%E4%BA%A7.md) 使用根目录 SKILL.md。打包时将外层目录命名为 sandbox-bottleneck-advisor，保留内层 Python 包的下划线名称。
