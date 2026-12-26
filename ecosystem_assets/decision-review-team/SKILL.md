---
name: decision-review-team
version: 0.1.0
author: em.Agent
kind: swarm-skill
description: |
  组织业务建模、方案推演、分析写作与独立复核，输出可追溯的方案对照报告。
  Use when 已有业务制度、对照方案和运行记录，需要跨角色做决策复核。
  Do NOT use for 普通问答、缺少对照数据的预测或自动执行业务变更。
roles:
  - id: lead
    kind: ai_agent
    purpose: 决策负责人，明确决策目标和比较对象，锁定项目、模型、方案、时段和基线
    skills: [paired-trial]
    tools: [list_experiments]
  - id: modeler
    kind: ai_agent
    purpose: 业务建模专家，逐条核查制度、岗位、工作量、权限和例外
    skills: [policy-reader, workload-quality]
    tools: [get_business_model]
  - id: planner
    kind: ai_agent
    purpose: 方案推演专家，按相同来单和约束比较基线与候选方案
    skills: [paired-trial, sandbox-bottleneck-advisor]
    tools: [get_comparison, prepare_retest]
  - id: writer
    kind: ai_agent
    purpose: 分析写作专家，将比较结果写成有范围、有证据、有局限的建议
    skills: [pilot-brief]
    tools: [get_evidence]
  - id: auditor
    kind: ai_agent
    purpose: 独立复核专家，独立检查资料、模型、方案、执行、指标、结论，决定退回或放行
    skills: [paired-trial, workload-quality]
    tools: [get_business_model, get_comparison, get_evidence]
---

# 业务决策复核团队

## Workflow

读取 dependencies.yaml、bind.md 和 workflow.md。先确认可用资料与授权。缺少连接器时只使用用户提供的脱敏副本。由负责人发起，宿主按交接条件核对每份结果，最后由独立复核专家检查各环节证据。

## Roles

- [决策负责人](roles/lead.md)依照现有实验列表、业务目标、用户授权，明确决策目标和比较对象，锁定项目、模型、方案、时段和基线。
- [业务建模专家](roles/modeler.md)依照确认版本、逐条引文、业务量表，逐条核查制度、岗位、工作量、权限和例外。
- [方案推演专家](roles/planner.md)依照确认模型、方案版本、同批来单和分流限制，按相同来单和约束比较基线与候选方案。
- [分析写作专家](roles/writer.md)依照复核允许使用的指标、证据编号和分析范围，将比较结果写成有范围、有证据、有局限的建议。
- [独立复核专家](roles/auditor.md)依照原始证据、已有运行事件与待审交付物，独立检查资料、模型、方案、执行、指标、结论，决定退回或放行。

## Files

- workflow.md 给出交接顺序、退回规则和验收条件。
- bind.md 限定预算、权限和失败处理。
- dependencies.yaml 声明五个可选技能、五个可选工具及角色绑定。
- roles/ 内每份岗位说明都含输入、输出与禁止行为。
