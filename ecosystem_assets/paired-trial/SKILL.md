---
name: paired-trial
description: 设计可复验的方案对照，在启动计算前发现输入、统计范围、随机种子或预算不一致。适合排班、自动化、流程优化等多方案比较。
---

# 对照实验设计

先列出要决定的事项、首要指标、不能下降的指标和对照对象。将明确要改的因素列成差异表。比较多个变化可以判断整体表现，不能据此断言单个因素的作用。

1. 参照 examples/valid.json 为每个方案提供版本 plan、共同业务模型 model、冻结输入 input、随机种子 seed 和统计范围 scope。共同输入应包含相同的来单、计费口径和时长。
2. objective 可选 wait、review、budget、operating_cost、work、response_time_minutes、resolution_rate 等。max_runs 取已经允许的计算次数。
3. 在本目录用 Python 3.12 执行 `python scripts/run.py < examples/valid.json`。用 examples/invalid.json 检查种子不一致的退回路径。逐项回答哪些条件相同、什么可以改变、需要几次计算。
4. 若 valid 为假，列出问题并暂停后续计算。通过后由用户确认，工具自身不启动计算。运行结束后仍需核对实际来单序列，输入编号相同不能替代执行审计。
