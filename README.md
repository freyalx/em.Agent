# AI入企沙盘 · em.Agent 队

**AI入企沙盘**是面向企业 AI 部署决策的多智能体沙盘平台。**上线前，先推演**：把同一批业务交给不同的人机分工方案，比较办结时间、排队位置与整班预算，再决定 AI 先接手哪些任务、哪些环节需要人工复核。

[观看演示视频（4 分 25 秒）](docs/demo/em-agent.mp4) · [中文字幕](docs/demo/em-agent.zh-CN.srt) · [解说稿](docs/demo/解说稿.md) · [快速启动](#快速启动) · [复现出库审核](#复现出库审核) · [生态资产](#生态资产与社区贡献)

---

## 普通出库单都交给 AI 预审，会更快吗？

仓库有 2 名单证员、1 名复核员。一个班次收到 96 笔普通单和 24 笔易碎品单。制度要求易碎品全部人工审核，AI 经手的普通单也要逐单复核。

[![出库审核实机回放，第 6 个时段，三套方案的关键岗位分别排队 5 单、5 单和 1 单](docs/demo/warehouse-replay.png)](docs/demo/em-agent.mp4)

**暂停在第 6 个时段**：人工方案有 5 单在等单证员；全量 AI 预审仍有 5 单排队，堵点转移到了复核员；50% 部分预审时复核员面前仅排 1 单。

**跑完整个班次**（120 单，统一快照与随机种子 42）：

| 普通单 AI 预审目标 | 平均办结 | 复核累计等待 | 运营成本 | 整班预算 |
| --- | ---: | ---: | ---: | ---: |
| 0% · 人工参照 | 13.25 分钟 | 0 分钟 | 760.00 元 | 1,200.00 元 |
| 100% · 全量预审 | 10.19 分钟 | 568.88 分钟 | **379.20 元** | 1,219.20 元 |
| 50% · 部分预审（实审 52 单） | **8.34 分钟** | 189.60 分钟 | 543.73 元 | 1,210.40 元 |

- **为什么运营成本最低，整班预算却最高？** 排班不变时，仍需支付 3 人整班工资 1,200 元（8 小时 × 50 元/小时），另加 96 次 AI 预审费用 19.20 元。
- **单因素复验**：保留全量预审方案，仅将复核员从 1 人增至 2 人，复核累计等待从 **568.88 降至 56.89 分钟**（下降约 90%），平均办结降至 **4.95 分钟**，每班需额外投入 400 元预算。
- **自动容量初筛**：按岗位最高负载率自动初筛时，系统为该场景给出 **45%** 候选方案，单均排队从 5.65 分钟降至 **2.58 分钟**。

---

## 快速启动

```bash
git clone --branch main https://github.com/freyalx/em.Agent.git
cd em.Agent
```

> 提示：若无需下载仓库中的演示视频 LFS 文件，可在克隆命令前加 `GIT_LFS_SKIP_SMUDGE=1`。

### 方式一：Linux / WSL 一键脚本启动（推荐）

准备 Python 3.12（venv 或 uv）、Node.js 22.12+ 与 npm，在仓库根目录执行：

```bash
bash scripts/linux.sh --provider offline
```

脚本自动配置隔离的 openJiuwen 0.1.22 与 AgentSociety 2.9.3 环境、构建前端并迁移数据库。启动后访问 [本机工作台](http://127.0.0.1:15207/)（健康检查：`http://127.0.0.1:15207/health`），按 `Ctrl+C` 停止。

- 端口被占用时可指定端口：`bash scripts/linux.sh --provider offline --port 15229 --api-port 18149`
- 指定解释器：`EM_PYTHON312=/path/to/python3.12 bash scripts/linux.sh --provider offline`

### 方式二：Docker Compose 部署

准备 Docker Engine 与支持 `--wait` 的 Compose v2（内置 PostgreSQL 16 与 Nginx）：

```bash
test -f .env || cp .env.example .env
docker compose up -d --build --wait
```

访问 [容器工作台](http://127.0.0.1:8080/)（健康检查：`http://127.0.0.1:8080/health`）。常用管理：`docker compose ps`、`docker compose logs -f backend`、`docker compose down`（不加 `-v` 以保留数据卷）。

### 方式三：前后端独立开发启动

<details>
<summary>展开查看 Linux x86_64 手动启动命令</summary>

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

### 可选模型配置

离线模式可直接体验示例建模、方案初筛、仿真回放与全流程程序复核。如需自由问答或发起 **openJiuwen SwarmFlow 五角色正式评审**，可通过以下任一方式接入模型：

- **网页端配置（推荐）**：登录工作台后点击「AI 模型」，选择 Qwen、DeepSeek、GPT、Gemini、Claude 或自定义 OpenAI 兼容接口，填写密钥并测试连接。网页密钥按账号隔离，仅驻留服务内存，不落业务库。
- **服务端默认配置**：设置 `EM_LLM_URL`、`EM_LLM_MODEL`、`EM_LLM_KEY`（Docker 在 `.env` 中设 `EM_LLM_PROVIDER=http`，Linux 脚本加 `--provider http`）。

---

## 复现出库审核

启动后注册登录，可直接点击首页 **「体验仓储案例（推荐）」** 进入第 ④ 步启动仿真；也可点击 **「新建项目」**，上传 [出库审核制度](examples/出库审核/出库审核制度.txt) 与 [出库审核业务量](examples/出库审核/出库审核业务量.csv) 从头体验完整五步流程：

1. **提出问题**：上传两份资料，确认目标与约束并采纳课题。
2. **业务建模**：核对岗位配置与制度原文依据，确认并冻结模型。
3. **方案共创**：生成或配置候选分工方案（0%、100%、50% 或自动初筛 45%），通过合规校验后定版。
4. **模拟对比**：以人工为参照，确认 120 单、8 小时与随机种子 42 启动仿真，在过程回放中观察队列转移。
5. **追因复盘与报告**：展开「核验与 C0–C6」核对证据，针对全量预审发起「复核员 1→2 人」单因素复验，最后保存并导出决策报告。

更多示例数据见 [examples/README.md](examples/README.md)（含会议室预约、订单审核与门店技术支持）。

---

## 核心技术与架构亮点

- **openJiuwen 全链路编排**：使用 `Workflow` / `WorkflowComponent` 编排建模与复核，用条件边（`blocked is False`）守住合规门禁，用 `@tool` 接入确定性算法，用 `SwarmFlow` 执行五角色顺序评审（确认前 0 次、确认后上限 5 次），并用 `agent-evolving` 开展离线技能回归与检查点恢复。
- **独立多智能体沙盘**：基于 `AgentSociety 2.9.3` 隔离运行，逐单仿真 0 次模型调用；单因素复验自动核验指纹并复用原参照，零重复仿真。
- **全流程可信验证**：规则贯穿建模、定版与逐单审计三阶段；每条结论绑定至事件证据库；支持基于 BPI Challenge 2012 公开日志的历史基线校准与防篡改容差校验（HTTP 422）。

---

## 生态资产与社区贡献

本队向 **Agentic Hub 送审 12 项可独立复用资产**（5 个 Skill、5 个 Plugin 共 14 个工具、1 个 Swarm Skill、1 个 MCP Connector），并向 **openJiuwen 官方仓库提交 4 份 PR**：
- `agent-core`：[#4606](https://github.com/openJiuwen-ai/agent-core/pull/4606)（JSON Schema 数组元素类型修复）、[#4607](https://github.com/openJiuwen-ai/agent-core/pull/4607)（工作流条件边路由文档示例）
- `agent-plugin`：[#46](https://github.com/openJiuwen-ai/agent-plugin/pull/46)（插件加载测试依赖隔离）、[#47](https://github.com/openJiuwen-ai/agent-plugin/pull/47)（独立技能回归评测工具）

[生态资产复核清单](ecosystem_assets/复核清单.md)列出了各项资产的链接和安装依赖。请在 Python 3.12 环境中运行以下命令，导出目标须为新目录。
```bash
python3.12 scripts/build_review.py ../em-agent-review
cd ../em-agent-review && python verify_skills.py && python -m pytest -q
```

可选 MCP Connector 使用方式见 [decision_connector/README.md](ecosystem_assets/decision_connector/README.md)。

---

## 目录结构与测试验收

```text
em.Agent/
├── backend/
│   ├── app/
│   │   ├── main.py          # FastAPI 入口（55 个业务 API 操作）
│   │   ├── modules/         # 账号、项目、建模、方案、实验、复核、五角色评审、报告
│   │   ├── algorithms/      # 7 个自研核心算法模块（制度/容量/排队/审计/决策/检查点/预算）
│   │   ├── integrations/    # openJiuwen、AgentSociety 适配与多厂商 LLM 客户端
│   │   └── workers/         # 后台仿真任务调度
│   ├── migrations/          # Alembic 数据库迁移
│   └── tests/  checks/      # 自动化测试与端到端校验脚本
├── frontend/                # Vue 3 + TypeScript 五步工作台与 Playwright E2E
├── ecosystem_assets/        # 独立 Skill / Plugin / Swarm Skill / MCP Connector
├── examples/                # 四组可上传企业示例资料
├── scripts/                 # Linux 一键启动、历史回测、离线演进与生态打包脚本
└── docs/                    # 演示视频、契约快照、验收记录与开源许可清单
```

- **测试通过**：后端 pytest **423/423**、前端 Playwright **44/44**、独立生态资产 pytest **36/36**、DeepAgent 14 工具 **28/28** 样例通过。
- **许可协议**：[MIT License](LICENSE) · [第三方依赖许可清单](docs/third_party_licenses.md)
