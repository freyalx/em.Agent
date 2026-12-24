---
name: pilot-brief
description: 把可追溯的方案指标写成企业试点建议。适用于已有成对证据、需要权衡解决率、主要目标和整班预算的决策报告。
---

# 试点建议与代价

先说业务决定，再列证据、代价、适用条件和暂停条件。必须区分推演、历史对照与真实试点。

1. 由上游取得已核验的 evidence，参考 examples/valid.json。键为运行编号加斜杠和指标名。两边的指标、单位和 scope 必须可比，解决率以 0 到 1 表示。
2. 在本目录用 Python 3.12 执行 `python scripts/run.py < examples/valid.json`。用 examples/invalid.json 检查解决率下降的情况。将 primary、quality 和 budget 原值及其 evidence_ids 一并交付。
3. hold 时说明哪个条件未满足。budget_review 时只申请增量预算评估。pilot_candidate 时提出有限范围、负责人、观察时段和回退条件，未知条件列为待确认。
4. 不将节约工时写成已节约工资。证据有冲突先退回。脚本只核对结构化证据的关系，原始台账的真实性需另行核实。
