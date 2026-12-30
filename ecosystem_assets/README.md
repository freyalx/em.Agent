# 多智能体决策实验室

这里收录从算境开发中提取的 12 项可复用能力。使用方可以单独验证制度、分工、证据和技能版本，也可以让团队技能组织五个角色复核同一份决策材料。每项正式名称、Agentic Hub 链接、登记记录和社区 PR 见[贡献与复核清单](复核清单.md)。

## 选择需要的能力

| 类型 | 使用场景 | 从哪里开始 |
| --- | --- | --- |
| Skill × 5 | 提取制度、核对业务量、设计对照、定位瓶颈、生成试点建议 | [policy-reader](policy-reader/SKILL.md) · [workload-quality](workload-quality/SKILL.md) · [paired-trial](paired-trial/SKILL.md) · [sandbox-bottleneck-advisor](sandbox_bottleneck_advisor/README.md) · [pilot-brief](pilot-brief/SKILL.md) |
| Plugin × 5 | 检查分工、计算容量、核实证据、评测技能、约束智能体操作，共 14 个工具 | [分工校验](plan_guard/README.md) · [计算模块](../backend/app/algorithms/) · [打包逻辑](../scripts/build_review.py) · [工具样例](tool_examples.json) |
| Swarm Skill × 1 | 将同一批证据依次交给决策、建模、推演、写作和独立复核角色 | [团队说明](decision-review-team/README.md) · [角色与交接条件](decision-review-team/workflow.md) |
| MCP 连接器 × 1 | 经授权读取项目、对比结果和证据，生成待确认的复验建议 | [连接器说明](decision_connector/README.md) · [调用示例](decision_connector/examples/sample_calls.json) |

平台与导出包共用业务算法。五个插件在导出时组装成独立目录，仓库不重复维护生成结果。连接器不能代替用户启动实验。工具执行成功只表示完成计算，结论还需检查返回值中的违规、缺失项和限制。

## 生成独立复核包

在仓库根目录使用已安装竞赛依赖的 Python 3.12，目标目录须尚未创建。下列命令仅在本机生成并检查文件。

```bash
python scripts/build_review.py ../em-agent-review
cd ../em-agent-review
python verify_skills.py
python -m pytest -q
```

逐项复验和依赖安装见[独立复核顺序](复核清单.md#独立复核顺序)。在装有 JiuwenSwarm 的环境中，可从正常的临时工作目录运行 `python verify_skills.py --swarm`，核对安装、重新加载、五角色交接和缺交付中止。不要将待导入目录设在宿主限制的系统或缓存路径内。

- [系统验收](../docs/testing/系统测试报告.md)说明哪些检查使用真实 SDK，哪些使用固定输入。
- [局部重放与候选技能](../docs/architecture/决策复核与生态开发.md#局部重放与候选技能)说明三个技能的演进、批准与回退。候选通过测试后仍需批准才能启用。
- 本版团队代码采用 [Apache 2.0](../LICENSE)。导出脚本将 `LICENSE` 和 [NOTICE](../NOTICE) 一并写入每个独立资产，历史送审包保持原版本。
