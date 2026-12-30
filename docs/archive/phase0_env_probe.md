# 阶段 0 环境探测

2026-12-14（北京时间），Linux。本次只核对本机安装、源码与服务可达性，没有启动仿真或写业务库。

## 仓库基线

从 [freyalx/em.Agent](https://github.com/freyalx/em.Agent) 的 `main` 克隆。创建分支时远端没有 `zpj`，本地从 `main` 的 `6d64d8abdd9c35c4c4de78e590ce6783c6737139` 切出。执行 `git -c core.quotepath=false ls-tree -r --name-only main` 的完整清单为

```text
docs/archive/项目开发公约.md
```

公约版本 v0.3。基线没有 backend、依赖清单、路由、迁移或测试配置。阶段 0 不创建公共骨架。

## Python 与 PostgreSQL

按解释器检查 Python 版本和已安装发行包元数据，另在默认环境及 Conda 环境检查两个 SDK 的模块发现结果。表中“—”表示该环境未检测到。

| 环境 | Python | pytest | Pydantic | FastAPI | SQLAlchemy | Alembic | AgentSociety |
|---|---|---|---|---|---|---|---|
| 默认 Conda base | 3.14.7 | — | 2.13.4 | — | — | — | — |
| Conda campus-sim-py312、societalai2q02 | 3.12.14 | 9.1.1 | — | — | — | — | — |
| Conda percyEnvpy311 | 3.11.16 | 9.1.1 | — | — | — | — | — |
| 系统 Python | 3.8.10 | 4.6.9 | — | — | — | — | — |
| 另一个项目的 SDK venv | 3.12.16 | — | 2.13.5 | 0.141.1 | 2.0.54 | — | agentsociety2 2.11.0 |
| 本次仓库外隔离 venv | 3.12.14 | 9.1.1 | 2.13.4 | — | — | — | — |

初始未激活项目 venv。独立测试用 Python 3.12 创建临时环境，禁用系统站点包，`pip check` 通过。无需更改公共依赖。可在仓库根目录复现（使用可用的 Python 3.12 解释器）：

```bash
python3.12 -m venv /tmp/em-phase0-venv
source /tmp/em-phase0-venv/bin/activate
python -m pip install pytest==9.1.1 pydantic==2.13.4
export PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS="-p no:cacheprovider"
pytest backend/tests/test_phase0_contracts.py
```

PostgreSQL 客户端命令 `psql`、`pg_isready` 不在 PATH。用系统 Python 调用系统 libpq 的 `PQping`，本机 `127.0.0.1:5432` 返回 0（接受连接）。未验证应用账号、具体数据库、服务端版本和建表权限。Docker daemon 无访问权限，未核实容器内部环境。

## AgentSociety 核对结果

**未在已检查环境中找到目标 2.9.3**（包名 `agentsociety` 或 `agentsociety2`）。另一个项目有 editable 安装的 `agentsociety2==2.11.0`。以下仅记录该安装所指源码（提交短号 `a4882a7`）的静态观察，不能据此认定 2.9.3 兼容。

| 核对点 | 2.11.0 本地证据（相对 agentsociety2 包） |
|---|---|
| 入口 | console script `agentsociety` 指向 `society.cli:main`。底层 `society.society.AgentSociety` 提供异步 `init()`、`step(tick)`、`run(num_steps, tick)`、`close()`。 |
| 提交 | `society/cli.py` 的 `ExperimentRunner(run_dir).run(config_path, steps_path, experiment_id=...)` 为异步方法。CLI 参数为 `--config init_config.json --steps steps.yaml --run-dir <运行目录> --experiment-id <编号>`，初始化配置可用 JSON 或 YAML，分别校验 InitConfig 和 StepsConfig。 |
| 状态 | 读取运行目录的 `pid.json`。字段有 pid、status、start_time、experiment_id，进度可能有 simulation_time、step_count。status 包括 running、completed、completed_with_errors、failed。部分步骤失败记录 step_failures，失败记录 error。仅 completed 和 failed 分支明确写 end_time。 |
| 回放 | `storage/replay_reader.py` 的 `ReplayReader(replay_dir).load_dataset_catalog()` 枚举 dataset_id、table_name、columns 等。先查数据集及列定义。按步响应 `backend/routers/replay.py` 的 ReplayStepBundle 含 step、t、layout_hint、positions（agent_id、lng、lat）、agent_state_rows、env_state_rows。状态行按数据集变化。 |

**阶段 2 先用 Mock Adapter** 验证配置提交、状态轮询、结果读取及失败分支。2.9.3 的入口签名、配置格式、状态值、回放目录及业务事件字段均待实机确认。联调时用最小退款场景核对任务编号、环节、事件时间、处理角色、结果、人工操作及成本依据。缺少事件、单价或有效分母时填 `missing_reason`，不能用位置或步数推算退款指标。引擎单次运行的步骤错误和多方案实验的部分失败分开处理。
