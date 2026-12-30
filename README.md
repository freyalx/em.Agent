# 算境 · AI 入企沙盘 | em.Agent 队

**面向企业 AI 部署决策的多智能体沙盘平台**

上线前，先推演。企业引入 AI 前，可以先在沙盘里还原现行流程，让不同的人机分工方案处理同一批任务，再根据办结时间、岗位负荷和整班预算选择试点方案。

[观看演示视频（2560 × 1440 · 60 fps · 4 分 58 秒，含解说与中文字幕）](docs/demo/em-agent.mp4)

**[Apache 2.0](LICENSE)** · [原创性与依赖](docs/submission/原创性与第三方依赖说明.md) · [快速启动](#快速启动) · [复现出库审核](#复现出库审核) · [系统架构](docs/architecture/系统架构.md) · [测试报告](docs/testing/系统测试报告.md) · [生态贡献](ecosystem_assets/README.md) · [全部文档](docs/README.md)

## 从单点能力评估到组织级部署决策

- **量化整体收益**　评估局部提效对整体业务效率与成本的影响。
- **预判组织影响**　识别人机分工变化带来的岗位负担转移与协作风险。
- **降低部署试错成本**　在真实业务改造前筛选值得投入的方案。

## 工作台怎么用

登录后可新建项目或体验样例。在左下角或右侧助手中选择模型和推理强度。助手根据当前环节、项目资料和已确认的版本回答问题。涉及修改时，先展示建议和依据，确认后再写入。

| 环节 | 要解决的问题 | 产出 |
| --- | --- | --- |
| ① 提出问题 | 希望改善什么，哪些限制必须遵守？ | 决策目标、评价指标、资料依据 |
| ② 业务建模 | 现有岗位如何分工，任务怎样交接？ | 可核对原文的业务模型 |
| ③ 方案共创 | 哪些任务可交给 AI，谁来接管或复核？ | 现行方案和候选方案的定版记录 |
| ④ 模拟对比 | 在相同业务量下，效率、负荷和预算怎样变化？ | 对比指标、岗位队列和逐笔回放 |
| ⑤ 追因复盘 | 是哪个环节造成差异，改变这个条件后结果如何？ | 单因素复验、试点建议和可导出的报告 |

## 快速启动

使用有仓库访问权限的账号，从主分支获取代码。首次安装需要联网或准备好依赖缓存。

```bash
git clone --branch main https://github.com/freyalx/em.Agent.git
cd em.Agent
```

视频由 Git LFS 管理。只运行代码可在克隆前设 `GIT_LFS_SKIP_SMUDGE=1`。需要本地播放时，安装 Git LFS 后从仓库根目录执行 `git lfs pull --include="docs/demo/em-agent.mp4"`。

任选一种方式启动。打开首页后注册账号，进入工作台，选择「体验仓储案例（推荐）」→「确认条件并启动仿真」。默认离线模式可以跑通示例，不消耗模型额度。多人体验时分别注册账号。

### Linux 或 WSL（推荐）

准备 Python 3.12 和 venv，或使用 uv。前端需要 Linux 版 Node.js 22.12 以上和 npm。

```bash
bash scripts/linux.sh --provider offline
```

打开[本机工作台](http://127.0.0.1:15207/)。脚本分别安装 openJiuwen 0.1.22 和 AgentSociety 2.9.3，检查推演引擎，构建前端并迁移数据库。按 Ctrl+C 停止。数据默认保存在 `~/.local/share/em-agent`，运行环境位于 `~/.cache/emagent-dev`。切换端口、PostgreSQL 和复测方法见[开发联调](docs/testing/真实环境联调.md)。

- 端口被占用时可用 `bash scripts/linux.sh --provider offline --port 15229 --api-port 18149`。
- 指定解释器可用 `EM_PYTHON312=/path/to/python3.12 bash scripts/linux.sh --provider offline`。

### Docker Compose

准备启用 BuildKit 的 Docker Engine 和支持 `--wait` 的 Compose v2。API 和推演引擎的依赖分别构建。首次下载较慢时，重新执行命令可复用已缓存的依赖。

```bash
test -f .env || cp .env.example .env
docker compose up -d --build --wait
```

打开[工作台](http://127.0.0.1:8080/)和[健康检查](http://127.0.0.1:8080/health)。Nginx 统一提供页面和接口，后端与 PostgreSQL 只在容器网络中通信。

- 首次启动前请按 [`.env.example`](.env.example) 设置 `.env` 的数据库密码和模型配置。默认发布到所有网卡，仅本机访问时设 `EM_WEB_PORT=127.0.0.1:8080`。共享部署请配置可信网络和 HTTPS。
- `docker compose ps` 查看状态，`docker compose logs -f backend` 查看日志。`docker compose down` 停止服务并保留数据库和资料卷。

<details>
<summary>展开查看 Linux x86_64 前后端独立开发命令</summary>

**终端 A · 后端 API**
```bash
python3.12 -m venv .local/api && python3.12 -m venv .local/society
.local/api/bin/python -m pip install -r backend/requirements-competition.txt -c backend/constraints-api-linux.txt
.local/society/bin/python -m pip install agentsociety2==2.9.3 -c backend/constraints-society-linux.txt
export EM_ENGINE=agentsociety EM_ORCHESTRATOR=openjiuwen EM_LLM_PROVIDER=offline
export EM_SOCIETY_PYTHON="$PWD/.local/society/bin/python"
export DATABASE_URL=sqlite:///.local/workspace.db EM_STORAGE="$PWD/.local/files"
export EM_RECOVER_LOCAL_RUNS=1 HF_HUB_OFFLINE=1 LITELLM_LOCAL_MODEL_COST_MAP=True
"$EM_SOCIETY_PYTHON" -I -X utf8 backend/app/integrations/agentsociety/business_runner.py --check
.local/api/bin/python -m alembic upgrade head
.local/api/bin/python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 18132
```

**终端 B · 前端 Vite**
```bash
cd frontend && npm ci
EM_API_TARGET=http://127.0.0.1:18132 npm run dev -- --port 15207 --strictPort
```

</details>

### 可选模型

| 入口 | 操作 |
| --- | --- |
| 工作台 | 点击「AI 模型」，选择 Qwen、DeepSeek、GPT、Gemini、Claude 或自定义 API。核对接口地址和模型 ID，填写密钥，测试连接后启用。 |
| 服务默认 HTTP 模型 | 配置 `EM_LLM_URL`（完整的 chat/completions 地址）、`EM_LLM_MODEL` 和 `EM_LLM_KEY`。Docker 另设 `EM_LLM_PROVIDER=http`，Linux 用 `--provider http` 启动。 |
| 本机 Codex CLI | 在同一 Linux 环境用 `codex login status` 确认已登录，再运行 `bash scripts/linux.sh --provider codex_cli`。仅用于可信的本机开发环境。默认模型不可用时，用 `EM_CODEX_MODEL` 指定账号可用的模型 ID。 |

自由问答需要接入模型。正式五角色评审需 HTTP 模型，整轮确认后最多请求五次，不启动新推演。工作台输入的密钥按用户隔离，保存在服务进程内存中，退出登录后清除。在线请求可能包含对话和选中资料的片段，请使用获准发送的资料。

## 复现出库审核

**人手不变，让 AI 预审多少普通出库单，平均办结最快？**

仓库一个班次有 2 名单证员和 1 名复核员。96 笔普通单可以由 AI 预审，预审后必须逐单人工复核。24 笔易碎品单只能由人审核。可以直接体验预置方案，也可以新建项目，上传[制度](examples/出库审核/出库审核制度.txt)和[业务量表](examples/出库审核/出库审核业务量.csv)，请助手保留全人工方案，再分别预审全部和一半普通单。

[![第六个时段，三套方案在关键岗位各有 5、5、1 单排队](docs/demo/warehouse-replay.png)](docs/demo/em-agent.mp4)

第六个时段，全人工方案有 5 单等单证员。全部预审后，5 单改为等复核员。部分预审时只有 1 单等复核。整班结束，三套方案各办结 120 单。

| 普通单 AI 预审目标 | 平均办结 | 复核累计等待 | 运营成本 | 整班预算 |
| --- | ---: | ---: | ---: | ---: |
| 0% | 13.25 分钟 | 0 分钟 | 760.00 元 | 1,200.00 元 |
| 100% | 10.19 分钟 | 568.88 分钟 | **379.20 元** | 1,219.20 元 |
| 50% | **8.34 分钟** | 189.60 分钟 | 543.73 元 | 1,210.40 元 |

运营成本按实际投入工时和 AI 用量计算。整班预算要支付 3 人整班工资 1,200 元，再加 AI 费用。部分预审比全人工平均每单快 4.91 分钟，每班多花 10.40 元。

**验证瓶颈**　只给全量预审方案增加一名复核员，复核累计等待从 568.88 分钟降至 56.89 分钟，平均办结降至 4.95 分钟，整班预算增加 400 元。回到三人排班，优先试点部分预审。

> 案例数据为虚构数据。演示固定随机种子 42，50% 是对照目标，本轮实际预审 52 笔普通单。另用岗位负荷自动初筛时，样例选出 45%，单均排队从 5.65 分钟降至 2.58 分钟。两者回答的问题不同。推演结论还需用企业历史数据和试点结果验证。

[定稿解说词与画面文字](docs/demo/解说稿.md) · [中文字幕](docs/demo/em-agent.zh-CN.srt) · [其他案例](examples/README.md)。

## 核心技术与架构亮点

| 技术问题 | 团队实现 |
| --- | --- |
| 自适应人机协作建模与模拟 | 把制度、业务量和岗位配置编译为可执行约束。计算各岗位的可用容量，筛选分工，再按任务到达和人员空闲情况逐笔调度。 |
| 全流程可信验证 | 贯穿建模、分工和执行检查同一套约束。从原始事件复算指标，核对报告依据。发现偏差后退回对应环节，保留原始记录并复验。 |
| 面向 RSI 的增量技能演进 | 把反馈转成候选规则，依据任务依赖和检查点重跑受影响环节，分组检查新旧版本。关键错误会阻止启用。当前支持离线验收、审批启用和回退，未开启自主递归更新。 |

openJiuwen Workflow 编排助手与业务工具，SwarmFlow 组织决策负责人、业务建模专家、方案推演专家、分析写作专家和独立复核专家。AgentSociety 2.9.3 在独立进程执行沙盘任务，逐单推演不消耗模型额度。系统还支持用 BPI Challenge 2012 历史日志回测基线，核对误差和适用条件。详见[复核方法与边界](docs/architecture/决策复核与生态开发.md)。

## 生态资产与社区贡献

团队已向 Agentic Hub 送审 **5 个 Skill、5 个 Plugin、1 个 Swarm Skill 和 1 个 MCP 连接器**，另向社区提交 4 份 PR。[独立使用与验证](ecosystem_assets/README.md) · [登记链接与审核记录](ecosystem_assets/复核清单.md)

- `agent-core`　[#4606](https://github.com/openJiuwen-ai/agent-core/pull/4606)（JSON Schema 数组元素类型修复）、[#4607](https://github.com/openJiuwen-ai/agent-core/pull/4607)（工作流条件边路由文档示例）
- `agent-plugin`　[#46](https://github.com/openJiuwen-ai/agent-plugin/pull/46)（插件加载测试依赖隔离）、[#47](https://github.com/openJiuwen-ai/agent-plugin/pull/47)（独立技能回归评测工具）

[MCP 连接器](ecosystem_assets/decision_connector/README.md)可以读取已授权的证据和对比结果。若需单独使用其他资产，可以在安装竞赛依赖后执行 `python scripts/build_review.py ../em-agent-review`，输出目录须为新目录。

## 仓库结构

```text
backend/           接口、业务模块、算法、集成、数据库迁移和测试
frontend/          首页、工作台、右侧助手和浏览器测试
ecosystem_assets/  可独立复用的能力、样例和贡献清单
examples/          可直接上传的业务制度与数据表
scripts/           启动、稳定性检查、回测、技能验收和导出
deploy/            Nginx 配置
docs/              架构、接口、测试、演示材料、参赛检查与历史档案
```

[系统架构与开发入口](docs/architecture/系统架构.md) · [完整 API](docs/api/openapi_workspace.json) · [验收与复现](docs/testing/系统测试报告.md) · [参赛检查](docs/submission/DEMO参赛检查清单.md) · [直接依赖](docs/submission/第三方依赖与许可证.md) · [许可与署名](NOTICE)

## 开源与署名

em.Agent 团队的业务建模、推演调度、逐单复核、技能演进与工作台代码采用 [Apache License 2.0](LICENSE)。[原创性与第三方依赖说明](docs/submission/原创性与第三方依赖说明.md)列出三项创新的实现、代码范围、依赖用途与数据来源。历史功能验收版本 [v1.0.0](https://github.com/freyalx/em.Agent/tree/v1.0.0) 保留当时的发布许可，详见 [NOTICE](NOTICE)。
