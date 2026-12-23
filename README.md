# AI 入企沙盘 · em.Agent

**企业 AI 部署决策平台**。在上线前预演人和 AI 的分工，比较不同方案对办理时间、人员负荷和成本的影响，帮助团队确定试点范围。

[决赛演示视频](docs/demo/em-agent.mp4) · [分段解说稿](docs/demo/解说稿.md) · [中文字幕](docs/demo/em-agent.zh-CN.srt) · [出库审核资料](examples/出库审核/) · [开发联调](docs/真实环境联调.md)

**决赛演示 · 出库审核**　让 AI 预审普通出库单，能否在不增员的情况下缩短办结时间？**00:22** 导入仓储资料，**01:20** 生成并校验三套方案，**02:02** 并排回放，**02:55** 追因与增员复验，**03:45** 保存并导出报告。

视频长 4 分 25 秒，1080p、30 fps、约 30 MB，使用 Git LFS 存储，可在文件页下载。画面已含中文字幕。

## 平台怎样帮助决策

业务人员可以直接描述需求、附上已有资料，在右侧与 AI 助手核对建议。简明视图展示当前结论，详细设置提供逐项编辑、版本管理和完整图表。

| 环节 | 需要回答的问题 | 交给下一步的结果 |
| --- | --- | --- |
| 提出问题 | 企业希望改善什么，怎样衡量？ | 业务目标、评估指标和限制条件 |
| 业务建模 | 今天由谁处理，工作怎样交接？ | 岗位、人数、流程图、规则来源和待验证假设 |
| 方案共创 | AI 能分担哪些任务，异常由谁接手？ | 经过权限和复核检查的方案版本 |
| 模拟对比 | 处理同一批任务，收益和代价各是多少？ | 各方案的可比指标和分项结果 |
| 追因复盘 | 差异发生在哪里，调整后是否改善？ | 任务证据、单因素复验结果和复盘报告 |

**门店案例**　两名技术专员既回答门店咨询，也排查收银故障。让 AI 分担咨询后，故障能否更早解决？上传[门店服务台工作说明](examples/门店技术支持/门店服务台工作说明.txt)，按[五步示例](examples/README.md)核对模型、比较分工并保存报告。示例数据均为虚构。

[![模拟对比页面，按收银故障查看两种分工的平均办结时间，右侧助手解释等待时间的变化](docs/demo/comparison.jpg)](examples/README.md)

## 在 Linux 或 WSL 启动

准备 Python 3.12 和 venv（或 uv）、Linux 版 Node.js 22.12 以上及 npm。以下命令在仓库根目录执行。首次启动会安装依赖、构建前端、迁移数据库，需联网或已有依赖缓存。

```bash
# 使用已在 Linux 环境登录的 Codex CLI
codex login status
bash scripts/linux.sh --provider codex_cli
```

打开[本机工作台](http://127.0.0.1:15207/)注册或登录。可以用[健康检查](http://127.0.0.1:15207/health)查看当前配置。按 Ctrl+C 停止服务。

| 使用方式 | 启动命令 | 说明 |
| --- | --- | --- |
| Codex CLI | `bash scripts/linux.sh --provider codex_cli` | 资料提取、对话和建议卡 |
| HTTP 模型 | `bash scripts/linux.sh --provider http` | 先设置 `EM_LLM_URL`、`EM_LLM_MODEL`、`EM_LLM_KEY` |
| 离线体验 | `bash scripts/linux.sh` | 可打开示例、手动编辑并运行对比，助手仅提供本地提示 |

模型会接收问题、相关对话和选中的资料片段。请使用允许发送的资料。默认 SQLite 数据库和上传文件在 `~/.local/share/em-agent`，依赖缓存在 `~/.cache/emagent-dev`。其他模型、PostgreSQL 和端口配置见[联调说明](docs/真实环境联调.md)。

<details>
<summary>仅下载代码，或补取完整视频</summary>

运行工作台无需视频。装有 Git LFS 的环境可在克隆时跳过大文件，需要视频时再拉取。请切换到包含本次改动的分支后执行最后一行。

```bash
GIT_LFS_SKIP_SMUDGE=1 git clone https://github.com/freyalx/em.Agent.git
cd em.Agent
git lfs pull --include="docs/demo/em-agent.mp4"
```

</details>

## 推演依据与边界

- **openJiuwen** 编排资料提取、规则校验、结果汇总和模型调用。用户采纳后才写入变更，保存运行条件与启动对比分开确认。
- **AgentSociety 2** 调度岗位智能体。平台固定任务输入与随机种子，按岗位容量、处理耗时、分流和复核规则推进事件，记录任务的处理、转交、等待与办结。
- **结果解释** 依据当前运行记录。助手可按业务目标选择已有指标。流程图用于核对业务，只有已配置的执行规则参与计算。单次测算依赖输入假设，需用历史数据和实际试点验证。

## 目录与维护入口

```text
backend/
  app/
    main.py          FastAPI 入口
    core/  db/       配置、权限、数据库会话与公共表
    modules/         账号、项目、助手、建模、方案、对比、报告
    integrations/    openJiuwen、模型客户端、方案校验、AgentSociety
    workers/         后台推演任务
  migrations/        Alembic 数据库迁移
  tests/  checks/    自动化测试与真实环境联调脚本
frontend/
  src/
    pages/           登录、工作台、个人中心与项目页面
    workspace/       右侧助手、简明视图与结果分析
      details/       五个环节的详细设置
    components/      导航、流程图、预览、预算与报告等组件
    domain/          业务量导入、指标、分析和示例数据
    styles/          公共样式与页面样式
    api.ts  store.ts 公共请求与状态管理
  tests/             Playwright 浏览器流程
scripts/             Linux 启动、依赖安装和稳定性检查
examples/            四组可上传的虚构业务资料
docs/
  demo/              成片、字幕、解说稿和界面预览
  archive/           早期环境记录、验证报告与旧版截图
```

**开发与验收**　[项目公约](docs/项目开发公约.md) · [后端实现](docs/后端实施与验收.md) · [完整接口](docs/openapi_workspace.json) · [方案、对比和复盘交接](docs/handoff_to_partner.md) · [测试与复现](docs/真实环境联调.md) · [参赛检查清单](docs/DEMO参赛检查清单.md)

### 生态资产与独立验收

- [人机分工合规插件](ecosystem_assets/plan_guard/README.md) 和 [仿真瓶颈诊断技能](ecosystem_assets/sandbox_bottleneck_advisor/README.md) 可复制到空目录分别安装运行。两份核心与后端通过字节一致性测试同步。
- [社区反馈复现](docs/openjiuwen_community_notes.md) · [直接依赖清单草稿](docs/third_party_licenses.md) · [项目许可](LICENSE)
- 在仓库根目录使用竞赛 API 环境运行 `python backend/checks/check_http_llm.py`。按启动器要求提前在进程环境中设置 EM_LLM_URL（完整 chat/completions 地址）、EM_LLM_MODEL、EM_LLM_KEY。自检向该端点发送三次合成请求，可能产生费用。依次检查 JSON、SSE 和经 openJiuwen 校验的待审批建议卡。通过返回 0，异常返回 1，未配置返回 2。不会打印凭据或采纳建议。切换服务时使用 `--provider http`。
- 本机已登录 Codex CLI 且已配置 EM_SOCIETY_PYTHON 后，运行 `python backend/checks/live_warehouse_full.py`。脚本使用临时 SQLite、示例资料和测试账号，代替测试用户明确执行确认、采纳、定版、仿真、增员敏感性复验和保存报告。仅在临时库中操作。输出按 step 标记的 JSON 数据，结束后清理库和回放。
- 维护者运行 `python backend/checks/build_advisor_examples.py` 可用实际 SDK 重新生成并覆盖诊断技能的两个示例。该操作无需在线模型。
