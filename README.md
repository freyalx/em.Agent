# AI 入企沙盘 · em.Agent

**上线前，先推演。** 把同一批业务交给不同的人机分工方案，比较办结时间、排队位置和整班预算，再决定 AI 先接手哪些任务、哪些环节需要人工复核。

[观看决赛演示（4 分 25 秒）](docs/demo/em-agent.mp4) · [中文字幕](docs/demo/em-agent.zh-CN.srt) · [解说稿](docs/demo/解说稿.md) · [快速启动](#快速启动) · [复现出库审核](#复现出库审核) · [开发联调](docs/真实环境联调.md)

## 普通出库单都交给 AI 预审，会更快吗？

仓库有 2 名单证员、1 名复核员。一个班次收到 96 笔普通单和 24 笔易碎品单。制度要求易碎品全部人工审核，AI 经手的普通单也要逐单复核。

[![出库审核实机回放，第 6 个时段，三套方案的关键岗位分别排队 5 单、5 单和 1 单](docs/demo/warehouse-replay.png)](docs/demo/em-agent.mp4)

**暂停在第 6 个时段**，左侧人工方案有 5 单等着单证员处理。中间方案把普通单全部交给 AI 预审，仍有 5 单排队，这次等的是复核员。右侧方案只预审一半，复核员面前仅排了 1 单。

**跑完整个班次**，三套方案各办结 120 单。人员不变时，预审一半的方案平均办结最快，全量预审的运营成本最低。

| 普通单 AI 预审目标 | 平均办结 | 复核累计等待 | 运营成本 | 整班预算 |
| --- | ---: | ---: | ---: | ---: |
| 0% · 人工参照 | 13.25 分钟 | 0 分钟 | 760.00 元 | 1,200.00 元 |
| 100% · 全量预审 | 10.19 分钟 | 568.88 分钟 | **379.20 元** | 1,219.20 元 |
| 50% · 部分预审 | **8.34 分钟** | 189.60 分钟 | 543.73 元 | 1,210.40 元 |

为什么全量预审的运营成本最低，整班预算却最高？运营成本按实际投入工时和 AI 用量计算。排班不变时，仍需支付 3 人整班工资 1,200 元（每人 8 小时、每小时 50 元），另加 96 笔预审的 AI 费用 19.20 元。

**验证复核瓶颈**　保留全量预审方案，只把复核员从 1 人增至 2 人。平均办结从 10.19 分钟降至 4.95 分钟，复核累计等待降至 56.89 分钟，整班预算增加 400 元。若不能增员，可优先试点部分预审。

> 数据来自决赛演示中的虚构案例，使用同一份输入快照和随机种子 42。50% 是分流目标，本轮实际预审 52 笔普通单。累计等待是各单等待时间之和。实际部署前还需用历史数据和小范围试点验证。

## 快速启动

在 Linux 或 WSL 中准备 Python 3.12 和 venv（或 uv）、Linux 版 Node.js 22.12 以上及 npm。首次运行会安装依赖、构建前端并迁移数据库，需要联网或已有依赖缓存。

```bash
GIT_LFS_SKIP_SMUDGE=1 git clone --branch zpj --single-branch https://github.com/freyalx/em.Agent.git
cd em.Agent
bash scripts/linux.sh --provider offline
```

打开[本机工作台](http://127.0.0.1:15207/)，注册或登录后点击「创建客服示例」体验已有方案。离线模式可以手工编辑和运行仿真。要让助手提取资料、生成方案和解释结果，请接入在线模型。

| 模型入口 | 使用方式 |
| --- | --- |
| 工作台内选择 | 点击左下角「AI 模型」或右栏模型名称，选择 Qwen、DeepSeek、GPT、Gemini、Claude 或自定义 API。核对接口地址和模型 ID，填写密钥，点击「测试连接」和「启用此模型」。 |
| Codex CLI | 在启动服务的 Linux 环境执行 `codex login status` 确认已登录，再运行 `bash scripts/linux.sh --provider codex_cli`。 |
| 服务默认 HTTP API | 在进程环境设置 `EM_LLM_URL`（完整的 chat/completions 地址）、`EM_LLM_MODEL`、`EM_LLM_KEY`，再运行 `bash scripts/linux.sh --provider http`。 |

工作台内填写的 API Key 按用户隔离，保存在服务进程内存中，退出登录后清除。在线模型会收到问题、相关对话和选中的资料片段。请只使用可信接口和获准发送的资料。

<details>
<summary>端口占用、数据位置与视频下载</summary>

- [健康检查](http://127.0.0.1:15207/health)可查看当前服务配置。按 Ctrl+C 停止服务。切换启动方式前请先停止旧进程。
- 默认端口被占用时，可运行 `bash scripts/linux.sh --provider offline --port 15217 --api-port 18142`，访问 [15217 工作台](http://127.0.0.1:15217/)。同时运行多个实例时，另设独立的 `EM_STATE_DIR`。
- 默认 SQLite 数据库和上传文件位于 `~/.local/share/em-agent`，依赖缓存在 `~/.cache/emagent-dev`。PostgreSQL 设置见[联调说明](docs/真实环境联调.md)。
- 上面的克隆命令跳过视频。安装 Git LFS 后，在仓库根目录运行 `git lfs pull --include="docs/demo/em-agent.mp4"` 即可下载。视频为 1080p、30 fps、约 30 MB，已含中文字幕。

</details>

## 复现出库审核

在首页点击「新建项目」，准备[出库审核制度](examples/出库审核/出库审核制度.txt)和[业务量表](examples/出库审核/出库审核业务量.csv)。接入在线模型后，可以这样提问。

> 在不增员、遵守现行复核制度的前提下，让 AI 预审多少普通出库单，才能缩短平均办结时间？请同时比较复核排队和整班预算。

| 视频位置 | 工作台步骤 | 操作与核对 |
| --- | --- | --- |
| 00:22 | ① 提出问题 | 上传两份资料，核对助手自动参考的版本。确认目标和限制后采纳课题。 |
| 00:50 | ② 业务建模 | 核对岗位人数和分工，展开易碎品的原文依据，检查制度第 4 行。确认流程图中参与仿真的环节后保存模型。 |
| 01:20 | ③ 方案共创 | 点击「AI 智能生成多套候选方案」。核对人工、全量、部分预审三套配置，采纳后逐一定版。与已有方案配置相同的草稿会自动跳过。 |
| 02:02 | ④ 模拟对比 | 以人工方案为参照，核对预填的 120 单、8 小时和种子 42。点击「确认条件并启动仿真」，在「过程动态回放」中同步播放或暂停。 |
| 02:55 | ⑤ 追因复盘 | 点开 E3、E4 证据徽章，核对等待时间和人工操作明细。点击「验证这个原因」，确认只增加一名复核员后启动复验。 |
| 03:45 | 保存报告 | 保存本轮结论，从「我的报告」重开，下载 Markdown 或打印为 PDF。 |

**找不到启动按钮？** 先检查同一模型下是否已有至少两套定版方案。展开「选择方案与参照」，勾选 2 至 4 套方案并指定参照。等待业务量表读取完成，核对数量、耗时、费用和随机种子。简明视图在条件就绪后显示启动按钮，详细设置中使用「开始对比」。

[其他示例](examples/README.md)涵盖门店技术支持、订单审核和会议室预约。也可查看[门店收银故障对比截图](docs/demo/comparison.jpg)。

## 推演与证据

- **openJiuwen** 编排资料读取、候选生成、规则校验和证据核验。助手给出建议，用户决定是否采纳、定版和启动仿真。
- **多智能体沙盘** 使用 AgentSociety 2.9.3，按岗位容量、处理耗时、分流和复核规则推进任务。回放取自运行事件，流程图中仅作示意的节点不计入推演。
- **单因素复验** 复用原实验的输入快照，只改变一个字段，保留原方案作对照。报告保存当轮结果和依据，便于事后重开核查。

### 可独立运行的 openJiuwen 生态资产

| 资产 | 用途 |
| --- | --- |
| [plan_guard](ecosystem_assets/plan_guard/README.md) | 对照业务规则检查候选分工，指出违规任务和原因。 |
| [sandbox_bottleneck_advisor](ecosystem_assets/sandbox_bottleneck_advisor/README.md) | 对比同一输入下的等待、操作量和成本，提出单字段复验建议。 |

两者均可独立安装，通过 CLI 或 openJiuwen 工具调用，无需启动工作台数据库。[社区反馈与复现](docs/openjiuwen_community_notes.md) · [第三方依赖](docs/third_party_licenses.md) · [MIT 许可](LICENSE)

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
ecosystem_assets/    可独立安装的合规校验插件与瓶颈诊断技能
scripts/             Linux 启动、依赖安装和稳定性检查
examples/            四组可上传的虚构业务资料
docs/
  demo/              成片、字幕、解说稿和界面预览
  archive/           早期环境记录、验证报告与旧版截图
```

**开发与验收**　[项目公约](docs/项目开发公约.md) · [后端实现](docs/后端实施与验收.md) · [完整接口](docs/openapi_workspace.json) · [方案、对比和复盘交接](docs/handoff_to_partner.md) · [测试与复现](docs/真实环境联调.md) · [参赛检查清单](docs/DEMO参赛检查清单.md)

### 维护者验证

在仓库根目录使用已安装竞赛依赖的 Python 环境运行以下脚本。前两项会调用在线模型，可能产生费用。

| 命令 | 前置条件与作用 |
| --- | --- |
| `python backend/checks/check_http_llm.py` | 配置上述 HTTP 环境变量。发送三次合成请求，检查 JSON、SSE 和待审批建议卡。通过返回 0，异常返回 1，未配置返回 2。 |
| `python backend/checks/live_warehouse_full.py` | 登录 Codex CLI，设置 `EM_SOCIETY_PYTHON`。在临时 SQLite 中验证出库审核、增员复验和报告保存，结束后清理。 |
| `python backend/checks/build_advisor_examples.py` | 设置 `EM_SOCIETY_PYTHON`，使用真实 SDK 重新生成并覆盖诊断技能的两个示例，无需在线模型。 |
