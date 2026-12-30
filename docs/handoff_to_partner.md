# 阶段 5 联调手册 · 师兄侧

分支 `zpj` · [公约 v0.3](项目开发公约.md) · [接缝与表结构](contracts_zpj.md) · [OpenAPI 快照](openapi_zpj.json) · [PostgreSQL 实测](archive/phase4_5_pg_verification.md)

## 接入范围

| 路径（相对仓库根目录） | 可接入内容 | ORM 表 |
|---|---|---|
| `backend/app/modules/plans/` | 方案草稿、定版、导出，6 个操作 | `plan_versions` |
| `backend/app/modules/experiments/` | 快照、提交、查询、对比、事件、复验，8 个操作 | `input_snapshots`、`experiments`、`runs`、`run_metrics` |
| `backend/app/modules/reports/` | 发现、报告冻结和「我的报告」，5 个操作 | `findings`、`reports` |
| `backend/app/modules/zpj_contracts.py` | 鉴权、模型、助手回执、报告及统一异常 | — |
| `backend/app/integrations/agentsociety/`、`backend/app/workers/` | Mock、SDK 适配器、事件指标、线程池执行器 | — |
| `backend/tests/` | 业务测试、`zpj_stubs/`、OpenAPI 防漂移和 PG 实机测试 | — |

共 19 个 HTTP 操作，3 个 Router 已含 `/api/v1`。账号、会话、项目、建模和助手接口由骨架侧提供。变更接口后从仓库根目录执行 `python backend/tests/test_openapi_snapshot.py`，检查 JSON 差异后运行 `pytest backend/tests/test_openapi_snapshot.py`。

## 挂载清单

- Python >= 3.12，FastAPI >= 0.121（使用 `Depends(..., scope="function")`），SQLAlchemy >= 2.0，Pydantic 2.x（>= 2.0）。版本下限与本次[实测版本](archive/phase4_5_pg_verification.md)分开核对。
- 7 表共享 `plans/models.py` 的 `PlansBase`。阶段 5 用一行 `from app.db.base import Base as PlansBase` 替换本地基类定义，路径按公共骨架调整。移除未使用的 `DeclarativeBase` 导入。Alembic 加载三个模块的 `models` 后再读取公共 `Base.metadata`，由迁移补齐项目和模型的跨模块外键。
- 将下列函数放进 `main.py`，在公共 `app` 上调用一次。传入同步 `sessionmaker`、提供请求级同步 Session 的 `get_db`、两个请求级依赖、仿真适配器实例和可写的回放根目录。首次联调用 `MockSimulationAdapter()`。数据库依赖负责释放 Session，业务路由已有事务边界。

```python
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI, Request

from app.integrations.agentsociety.mock_adapter import MockSimulationAdapter
from app.modules.experiments import router as experiments
from app.modules.experiments.service import ExperimentService
from app.modules.experiments.store import SqlAlchemyRunStore
from app.modules.plans import router as plans
from app.modules.plans.service import PlanService
from app.modules.reports import router as reports
from app.modules.reports.service import ReportService
from app.workers.runner import SimulationWorker


def mount_zpj(app: FastAPI, *, session_factory, get_db, get_auth,
              get_model_reader, adapter, artifact_root):
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        worker = SimulationWorker(adapter, SqlAlchemyRunStore(session_factory), artifact_root)
        app.state.zpj_worker = worker
        try:
            yield
        finally:
            worker.shutdown(wait=True)

    def plan_service(auth=Depends(get_auth), reader=Depends(get_model_reader)):
        return PlanService(auth, reader)

    def experiment_service(auth=Depends(get_auth), reader=Depends(get_model_reader)):
        return ExperimentService(auth, reader)

    def report_service(auth=Depends(get_auth)):
        return ReportService(auth)

    def worker(request: Request):
        return request.app.state.zpj_worker

    plans.register_contract_error_handlers(app)
    app.dependency_overrides.update({
        plans.get_db: get_db,
        plans.get_plan_service: plan_service,
        experiments.get_experiment_service: experiment_service,
        reports.get_report_service: report_service,
        experiments.get_worker: worker,
    })
    group = APIRouter(lifespan=lifespan)
    for router in (plans.router, experiments.router, reports.router):
        group.include_router(router)
    app.include_router(group)


# app、SessionLocal、三个依赖函数和 artifact_root 由公共骨架提供。
mount_zpj(
    app, session_factory=SessionLocal, get_db=get_db, get_auth=get_auth,
    get_model_reader=get_model_reader, adapter=MockSimulationAdapter(),
    artifact_root=artifact_root,
)
```

三个模块共享同一个 `plans.get_db`。后台线程用 `session_factory` 自建会话。关闭应用时先等 Worker 结束，再释放连接池。异常注册会处理全局 `ContractError` 和 `RequestValidationError`，公共骨架已有处理器时请合并注册，保留 `{code, message, detail}`。

## 双方需确认的四项

### 1. 账号和项目提供 AuthContext

| 成员 | 约定 |
|---|---|
| `current_user` 属性 | 从会话 Cookie 取 `user_id`、`email`、`nickname`，无会话抛 `UnauthorizedError`（401） |
| `assert_project_owner(project_id, user_id)` | 校验当前用户和项目，越权或不存在抛 `NotFoundError`（404） |
| `list_owned_project_ids(user_id) -> list[str]` | 只返回本人项目，无项目返回 `[]`。供 `GET /experiments` 和 `GET /me/reports` 先过滤再计数分页 |

### 2. modeling 返回已确认模型

请确认 `ConfirmedModelReader.get_confirmed_model(project_id, model_version_id)` 的字段映射。项目内找不到版本返回 404，未确认返回 409（`model_unconfirmed`）。最小示例为

```json
{
  "id": "refund-v1", "project_id": "project-a", "version": 1, "status": "confirmed",
  "roles": [{"id": "support"}, {"id": "finance"}],
  "workflow": {"steps": ["受理", "复核"]},
  "rules": [{"task_type": "退款", "ai_allowed": true}, {"task_type": "高额退款", "human_only": true}],
  "capacities": {"support": 2, "finance": 1}
}
```

`roles[].id` 对应 `capacities[role_id]` 的键，容量用非负整数，参与处理或必需复核的岗位需有正容量。按 `rules[].task_type` 匹配，`ai_allowed=false` 或 `human_only=true` 均限制为人工处理。字段不同时请先给出映射。

### 3. assistant 持有建议卡事务

**方案采纳。** UI 先向 `PATCH /api/v1/assistant-actions/k1` 发送 `{"edited_value":"华南试点版"}`，再向 `POST /api/v1/assistant-actions/k1/apply` 发送 `{"expected_revision":3}`。后端从会话和卡片确定用户、项目、目标及动作。以下是传给 `PlanService.apply_plan_action(db, **kwargs)` 的参数和成功回执。

```json
{"project_id":"project-a","user_id":"A","plan_id":"p7","action_type":"update_plan_title","final_value":"华南试点版","expected_revision":3,"action_id":"k1"}
```

```json
{"action_id":"k1","status":"applied","target":{"type":"plan","id":"p7","revision":4}}
```

| `action_type` | `final_value` |
|---|---|
| `update_plan_title` | 非空字符串，如 `"华南试点版"` |
| `update_plan_change_note` | 字符串，如 `"仅调复核容量"` |
| `update_plan_config` | 完整 `PlanConfig`，整体替换，省略的字段按默认值重置 |
| `patch_plan_config` | 顶层合并，如 `{"role_capacities":{"finance":4}}`，整个子字典或数组会被替换 |

采纳后按回执重新读取 `GET /api/v1/plans/p7`。过期修订返回 409 和 `detail.current_revision`，保留用户输入。定版只读，需另存草稿。

**复验确认。** 仅在用户确认启动后调用 `ExperimentService.apply_retest_action(db, project_id=..., user_id=..., experiment_id=..., final_value=..., action_id=...)`。`experiment_id` 是父实验，`base_plan_version_id` 必须出现在父实验中。以下两种 `final_value` 二选一。

自动派生并定版新方案，沿用父实验的模型和快照，默认保留基线。

```json
{"base_plan_version_id":"p8","plan_title":"B 扩容","single_change":{"path":"role_capacities.finance","old_value":1,"new_value":4,"reason":"核对复核等待"}}
```

复用已有定版方案，候选配置与原方案只能有声明的这一处变化，省略 `plan_title`。

```json
{"base_plan_version_id":"p8","candidate_plan_version_id":"p9","keep_baseline":true,"single_change":{"path":"role_capacities.finance","old_value":1,"new_value":4}}
```

回执指向新实验。

```json
{"action_id":"k2","status":"applied","target":{"type":"experiment","id":"e2"}}
```

**两类卡片共用以下顺序。**

1. 在用户和项目范围内按 `action_id` 执行 `SELECT ... FOR UPDATE`。校验卡片归属、来源和目标。已采纳先返回原回执，跳过修订检查和派发。
2. 未采纳时用同一 `db` 调用相应 `apply_*`，服务只写入并 `flush`。助手保存最终值、`applied`、结果编号及 `result.model_dump(mode="json")`，一起 `commit`。任一步失败整体 `rollback`。
3. 仅对本次新建且已提交的复验执行下列调用。调度失败时保留已提交的实验编号，按编号查状态。线程池拒绝任务会记录失败并返回 503。

```python
from app.modules.experiments.service import dispatch_experiment

child_id = result.target.id
requests = experiment_service.build_run_requests(db, child_id)
dispatch_experiment(db, worker, child_id, requests)
```

### 4. AgentSociety 版本和退款事件

公约目标为 2.9.3，[本机探测](archive/phase0_env_probe.md)只在另一隔离环境发现 `agentsociety2==2.11.0`。请双方确认最终版本、`agents` 与 `env_modules` 的配置，以及退款事件由哪个回放数据集提供。需要 `event_type` 或 `business_event` 记录，包含事件与任务编号、顺序、时间、环节、岗位、结果、工时、操作量和成本。字段见 [BusinessEvent](../backend/app/integrations/agentsociety/schemas.py)。事件下钻还需按运行目录生成标准 `events.jsonl`。当前实测采用 Mock，真实 SDK 的映射和回放落盘待联调。

## 「我的」页读取报告

`GET /api/v1/me/reports?page=1&page_size=20` 只返回摘要，按创建时间和编号倒序。默认第 1 页，每页 20，最多 100。

```json
{"items":[{"id":"r1","project_id":"project-a","experiment_id":"e1","title":"退款复盘","created_at":"2026-12-14T12:00:00Z"}],"total":1,"page":1,"page_size":20}
```

`GET /api/v1/reports/{id}` 在快照中写作 `/api/v1/reports/{report_id}`。打开 `/api/v1/reports/r1` 返回冻结正文和运行编号。

```json
{"id":"r1","project_id":"project-a","experiment_id":"e1","title":"退款复盘","created_at":"2026-12-14T12:00:00Z","body":"# 退款复盘\n\nB 方案复核等待较长。","run_ids":["run-a","run-b"]}
```

同一后端可直接绑定当前请求的会话。用户编号取自登录上下文，越权和不存在均返回 404。

```python
from app.modules.zpj_contracts import PageParams

reader = ReportService(auth).bind(db)
user_id = auth.current_user.user_id
page = reader.list_my_reports(user_id, PageParams(page=1, page_size=20))
if page.items:
    report = reader.get_report(user_id, page.items[0].id)
```
