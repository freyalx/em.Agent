# 算境文档导航

初次体验先看[首页与启动步骤](../README.md#快速启动)，再用[出库审核资料](../examples/出库审核/)跑一轮对比。核对发布结果请看[系统测试报告](testing/系统测试报告.md)。

| 目的 | 入口 |
| --- | --- |
| 理解系统如何运行 | [系统架构](architecture/系统架构.md) · [决策复核、成本和技能演进](architecture/决策复核与生态开发.md) |
| 查阅方案来源 | [核心创新、生态使用与生态贡献原方案](architecture/核心创新、生态使用与生态贡献.md) · [阶段验收记录](testing/核心创新验收记录.md) |
| 联调接口与数据库 | [完整 OpenAPI](api/openapi_workspace.json) · [方案、对比和复盘接口子集](api/openapi_zpj.json) · [接口与数据约定](api/接口与数据约定.md) |
| 启动和复测 | [Linux / WSL 开发联调](testing/真实环境联调.md) · [系统测试报告](testing/系统测试报告.md) |
| 独立使用生态资产 | [源码与导出方法](../ecosystem_assets/README.md) · [12 项资产与 4 份社区 PR](../ecosystem_assets/复核清单.md) |
| 核对演示 | [完整解说稿](demo/解说稿.md) · [78 条中文字幕](demo/em-agent.zh-CN.srt) · [逐单回放](demo/warehouse-replay.png) · [方案对比](demo/comparison.jpg) |
| 核对自研范围与数据来源 | [原创性与第三方依赖说明](submission/原创性与第三方依赖说明.md) · [Apache 2.0](../LICENSE) · [署名](../NOTICE) |
| 准备提交材料 | [DEMO 检查清单](submission/DEMO参赛检查清单.md) · [第三方依赖与许可证](submission/第三方依赖与许可证.md) · [早期社区反馈记录](submission/openjiuwen_community_notes.md) |

## 演示索引

[观看决赛演示](demo/em-agent.mp4)（2560 × 1440，60 fps，4 分 58 秒）。索引按定稿字幕的时间取整。

| 时间 | 内容 |
| --- | --- |
| 00:00–00:58 | 平台定位、登录、模型选择、右侧助手和五步工作台 |
| 00:58–01:21 | 提出出库审核问题，确认目标、人员、业务量和例外规则 |
| 01:21–01:36 | 制定三套方案，拦截越权修改并确认定版 |
| 01:36–02:03 | 对比同一批任务，回放岗位排队，定位复核瓶颈 |
| 02:03–02:23 | 增员复验，回到原排班给出试点建议，保存并导出报告 |
| 02:23–02:53 | 应用价值 |
| 02:53–04:12 | 自适应建模与模拟、全流程可信验证、面向 RSI 的增量技能演进 |
| 04:12–04:35 | openJiuwen 的使用 |
| 04:35–04:58 | 生态贡献与结尾 |

## 历史资料

[项目开发公约](archive/项目开发公约.md)、[早期后端验收](archive/后端实施与验收.md)、[模块交接](archive/handoff_to_partner.md)、[初期环境](archive/phase0_env_probe.md)、[早期数据库复验](archive/phase4_5_pg_verification.md)和[旧界面](archive/preview/)保留开发过程。启动命令、模型约束和测试结果以本版说明为准。
