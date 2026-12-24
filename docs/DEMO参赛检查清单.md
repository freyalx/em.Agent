# AI 入企沙盘 · DEMO 参赛检查清单

> 当前为本地开发版。复测方法见[真实环境联调](真实环境联调.md)，样例见[体验资料](../examples/README.md)。尚未对外提交。

2026 年 12 月 15 日核对本地代码、官方样例和开发要求。

**先按 12 月 27 日 24 时截止，争取 12 月 26 日提交。** [晋级公示](https://developer.huaweicloud.com/competition/information/1300000328/html4)列出了 em.Agent 和 AI 入企沙盘，与[赛事介绍](https://developer.huaweicloud.com/competition/information/1300000328/introduction)和[开发说明第七节](https://developer.huaweicloud.com/competition/information/1300000328/html5)的 12 月安排一致。页面顶部另显示 2027 年 1 月 31 日，在组委会明确延期前按前者执行。

## 1. 先分清要求

- **必须能运行。** 保持初赛方向，用一至两个核心场景展示用户输入、Agent 理解与规划、执行和输出。可用虚构或脱敏资料，核心效果要由程序当场产生。要能处理异常，核心服务至少连续稳定运行 30 分钟，支持多人轮流体验。
- **生态要认真做。** [开发说明第 2、3、5 节](https://developer.huaweicloud.com/competition/information/1300000328/html5)鼓励使用 openJiuwen，建议评分为创新与应用 30 分、技术与系统 30 分、生态使用 20 分、生态贡献 20 分。单 Agent 可行，第三方模型和工具可用。没有要求同时上 agent-core、JiuwenSwarm 和全部资产类型。生态说明要交，贡献按实际完成情况写。
- **已有基础可复用。** 登录、项目、资料、五步工作区、右侧对话及建议卡、版本、报告和复验界面已具备。本机 Codex CLI 已实测资料整理、建模与对话。仓储和会议室案例用虚构资料联调，复测命令见[真实环境联调](真实环境联调.md)。

## 2. 开发和验收进度

| 项目 | 已完成 | 还要验收 |
|---|---|---|
| 业务工作台 | 已接入五步工作区、右侧助手、建议确认、版本和报告 | 双方交叉验收，核对主分支和启动说明 |
| openJiuwen | 建模和助手使用工作流，右栏可查看步骤 | 在目标运行环境验证模型响应和异常恢复 |
| 执行与证据 | Linux 可安装公开版 AgentSociety，保存执行来源和逐条业务事件 | 升级 SDK 时复查批量执行接口和事件一致性 |
| 生态工具 | [本地候选](../ecosystem_assets/复核清单.md)含 5 个技能、5 个插件、1 个团队技能和 1 个连接器。已在本机验证技能安装和工具调用 | 等待组员复核和授权，尚未对外提交 |
| 稳定性 | Linux 已验证独立安装、双账号隔离、PostgreSQL 和浏览器流程 | 更换部署环境或模型后重测 |

本机 WSL 使用 openJiuwen、公开版 AgentSociety 2.9.3 和 Codex CLI，订单案例从上传资料到复验报告走通。另在同一服务轮流检查两个测试账号，连续 1,806.97 秒，151 次检查，最长间隔 12.18 秒，8 次方案运行全部结束。稳定性脚本不测试持续调用语言模型。最后拆分预算模块后，后端通过 292 项测试，含 PostgreSQL 16，浏览器通过 3 条流程。持续运行记录来自拆分前的同一组功能。

简明视图版已用 Codex CLI、openJiuwen 和 AgentSociety 2.9.3 完成门店案例的真实联调。后端 279 项通过、15 项跳过，后续针对性复测 27 项通过、8 项跳过。浏览器 4 条流程通过。本轮未重新验证 PostgreSQL 并发和持续运行。

尚未实测外部 HTTP 模型账号。已用本机 HTTP 服务验证请求、流式回复和中断处理。Codex CLI 要在本机登录，交给评委前需确认可用的模型配置。给出可访问的源码地址、运行说明、技术材料和生态贡献证据后再核验交付。

## 3. 核心流程怎么验

1. 上传本项目制度和业务量表。用[右侧助手](../backend/app/modules/assistant/generation.py)整理场景、目标、评估重点和限制。检查资料依据，采纳前不改项目。
2. 提取并核对岗位、任务和例外规则。对照[校验工具](../ecosystem_assets/plan_guard/README.md)确认 AI 禁入项和复核人，定版两份方案并按相同输入对比。
3. 查看[运行记录](../backend/app/modules/experiments/replay.py)，核对筛选类型、任务数和等待时间。只改一个条件复验并保存报告。说明结果依赖输入假设。

## 4. 按官方样例打包

[赛题详情](https://developer.huaweicloud.com/competition/information/1300000328/circumstance)写视频 3 分钟内、ZIP 不超过 500 MB。[开发说明第 4 节](https://developer.huaweicloud.com/competition/information/1300000328/html5)写视频 5 分钟内、单片不超过 500 MB。[决赛演示视频](demo/em-agent.mp4)以出库审核为例，全长约 4 分 25 秒，1080p、30 fps、MP4，约 30 MB。成片符合上述 5 分钟口径，超过 3 分钟口径，提交前需核对最终规则。

赛题详情沿用创意作品命名，决赛建议按 DEMO 专项说明命名为 `DEMO-em.Agent-AI入企沙盘.zip`。下列目录来自官网附件。源码放个人 GitHub 或 AtomGit，提交包只放仓库链接和材料。

| 文件 | 应补内容 |
|---|---|
| README.md | 可访问的仓库链接、版本、项目简介、启动和体验步骤、示例资料位置 |
| docs/architecture.md | 实际架构图、各模块职责、助手与工具的调用关系 |
| docs/technical_solution.md | 核心流程、实测结果、异常处理、已知限制、数据来源及第三方许可证 |
| docs/deployment.md | 环境版本、模型和引擎配置、启动与排错、稳定性验证 |
| demo/demo_video.mp4 | 展示一次完整决策，把平台操作、助手调用和结果证据拍清楚 |
| ecosystem/ecosystem_report.md | 分开写用了什么、贡献了什么，附源码、运行记录、独立调用示例及已有发布链接 |
| presentation/defense.pptx | 现有 10 页为初赛版，补实测结果、真实截图、生态使用与贡献、团队介绍。官方建议 10–25 页 |

**提交前复核**　团队确认原创和可公开范围，逐项注明第三方来源与许可证，移除密钥、登录凭据和个人数据。获奖作品有开源安排。视频、文档、仓库和生态证明须与实际实现一致。
