# 师兄侧跨模块契约与七张业务表

依据[项目开发公约 v0.3](项目开发公约.md)第 3–7 节。阶段 0 的交付物是[协议和模型](../backend/app/modules/zpj_contracts.py)、测试替身与设计。尚未注册路由、实现持久化服务或运行迁移。下文的 ID 使用非空字符串，时间使用带时区的 ISO 8601 字符串。公约未细化的字段、错误码和同步调用签名是本阶段联调提案。

## 公共 HTTP 约定

统一前缀 `/api/v1`，用会话 Cookie 识别用户。先认证，再按项目归属查资源，最后检查版本和状态，避免越权请求得知当前修订号。直接按编号读取也执行同一检查。

- 列表参数 `page` 从 1 开始，默认 1。每页 `page_size` 为 1–100，默认 20。返回 `items`、可见记录总数 `total`、`page`、`page_size`。空页仍返回四个字段。
- 错误体为 `{"code": str, "message": str, "detail": dict | None}`。适配层用异常的 `status_code` 和 `body.model_dump(mode="json")` 直接响应。无详情时保留 `"detail": null`，不要再包一层 detail。

| HTTP | code | 触发条件 |
|---|---|---|
| 401 | unauthorized | 未登录或会话失效 |
| 404 | not_found | 不存在、他人资源或不属于指定项目，响应一致 |
| 409 | revision_conflict | 草稿修订号过期，detail 必含整数 current_revision，保留原内容 |
| 409 | model_unconfirmed | 模型尚未确认 |
| 409 | plan_frozen | 定版只读，修改须另存草稿 |
| 409 | plan_version_mismatch | 所选方案版本与比较要求或绑定模型不符 |

例如 `{"code":"revision_conflict","message":"请重新核对","detail":{"current_revision":4}}`。

## 接缝 A · 师兄消费账号、项目和建模能力

1. `AuthContext.current_user` 是请求级属性，返回 `CurrentUser(user_id, email, nickname)`，无会话抛 UnauthorizedError。把其中的 user_id 传给 `assert_project_owner(project_id, user_id)`，成功返回 None，越权或项目不存在抛 NotFoundError。
2. “我的实验”使用 `AuthContext.list_owned_project_ids(user_id) -> list[Id]` 获取当前账号拥有的项目编号。user_id 来自 current_user，未登录抛 UnauthorizedError，冒用其他账号抛 NotFoundError。无项目时返回空列表。查询先按项目范围过滤再计数、分页，`GET /api/v1/experiments?status=running` 同时包含 queued 和 running。
3. 归属校验后调用 `ConfirmedModelReader.get_confirmed_model(project_id, model_version_id)`。按两个 ID 匹配，查无记录抛 NotFoundError，非 confirmed 抛 ConflictError。返回已确认快照，含 id、project_id、version（正整数）、status（confirmed）、roles、workflow、rules、capacities。roles 和 rules 暂定对象数组，workflow 和 capacities 暂定对象，内部字段待 modeling 联调。调用方不得回写原模型。

测试替身见 [zpj_stubs](../backend/tests/zpj_stubs/__init__.py)。FakeAuthProvider 用 A、B、None 切换会话，分别拥有 project-a、project-b 或未登录。project-a 下 refund-v1 是电商售后退款 V1，refund-draft 是未确认的 V2。后续可注入实现相同 Protocol 的 SQLite 或 PostgreSQL 读取器。

## 接缝 B · assistant 调用方案与复验服务

以下为两个独立服务实例的调用形式。db 是外部会话，其他参数仅限关键字。final_value 取用户编辑后的最终 JSON 值。返回模型经 `model_dump(mode="json")` 序列化。

```python
apply_plan_action(db, *, project_id, user_id, plan_id, action_type, final_value, expected_revision, action_id)
apply_retest_action(db, *, project_id, user_id, experiment_id, final_value, action_id)
```

公约第 5 节中，用户先 PATCH 卡片 k1 把标题改为“华南试点版”，再 POST 采纳并传 expected_revision=3。方案服务只更新 p7，成功返回

```json
{"action_id":"k1","status":"applied","target":{"type":"plan","id":"p7","revision":4}}
```

复验的 experiment_id 指父实验。仅展示或编辑建议不会启动任务。用户确认启动且校验唯一改动后，返回新实验编号

```json
{"action_id":"k2","status":"applied","target":{"type":"experiment","id":"e2"}}
```

### 原子性与重试

1. assistant 开事务，在用户和项目范围内按 action_id 锁定建议卡，校验来源、目标与动作类型。已采纳则读取持久化的原始结果返回，先于修订号检查。不能根据草稿最新 revision 重建历史响应。
2. 两个入口沿用同一 db 和卡片幂等检查。方案服务与手工保存共用逻辑，按项目、目标、草稿状态和 expected_revision 条件更新，成功 revision 加一。未命中按权限、状态和修订号区分错误。复验服务校验父实验和 single_change，只创建一条排队记录。
3. 服务仅可 flush，不自行 commit、rollback 或关闭 db。assistant 在同一事务保存最终值、卡片 applied 状态、结果编号和当时的返回值（含方案 revision）。任一步失败由调用方整体回滚。并发双击由同一卡片行锁串行化。worker 只领取已提交的排队记录。
4. 真实会话、行锁、重复提交和回滚待公共表接入 PostgreSQL 后验收。阶段 0 只验证回写结构。

## 接缝 C · “我的报告”

两个 GET 都没有请求体。下面的 JSON Schema（Draft 2020-12）分别描述解析后的 query 或 path 及 HTTP 200 响应。用户编号来自会话。列表按 projects 所有者过滤后计数和分页，按 created_at、id 逆序。详情按报告关联项目校验权限。未登录返回 401，详情不可见或不存在返回相同的 404。

### GET `/api/v1/me/reports`

请求 query · `PageParams`

```json
{
  "additionalProperties": false,
  "properties": {
    "page": {
      "default": 1,
      "minimum": 1,
      "type": "integer"
    },
    "page_size": {
      "default": 20,
      "maximum": 100,
      "minimum": 1,
      "type": "integer"
    }
  },
  "type": "object"
}
```

响应 · `Page[ReportSummary]`

```json
{
  "$defs": {
    "ReportSummary": {
      "additionalProperties": false,
      "properties": {
        "id": {
          "minLength": 1,
          "type": "string"
        },
        "project_id": {
          "minLength": 1,
          "type": "string"
        },
        "experiment_id": {
          "minLength": 1,
          "type": "string"
        },
        "title": {
          "type": "string"
        },
        "created_at": {
          "format": "date-time",
          "type": "string"
        }
      },
      "required": [
        "id",
        "project_id",
        "experiment_id",
        "title",
        "created_at"
      ],
      "type": "object"
    }
  },
  "additionalProperties": false,
  "properties": {
    "items": {
      "items": {
        "$ref": "#/$defs/ReportSummary"
      },
      "type": "array"
    },
    "total": {
      "minimum": 0,
      "type": "integer"
    },
    "page": {
      "minimum": 1,
      "type": "integer"
    },
    "page_size": {
      "maximum": 100,
      "minimum": 1,
      "type": "integer"
    }
  },
  "required": [
    "items",
    "total",
    "page",
    "page_size"
  ],
  "type": "object"
}
```

### GET `/api/v1/reports/{id}`

请求 path · `ReportPath`

```json
{
  "additionalProperties": false,
  "properties": {
    "id": {
      "minLength": 1,
      "type": "string"
    }
  },
  "required": [
    "id"
  ],
  "type": "object"
}
```

响应 · `ReportDetail`

```json
{
  "additionalProperties": false,
  "properties": {
    "id": {
      "minLength": 1,
      "type": "string"
    },
    "project_id": {
      "minLength": 1,
      "type": "string"
    },
    "experiment_id": {
      "minLength": 1,
      "type": "string"
    },
    "title": {
      "type": "string"
    },
    "created_at": {
      "format": "date-time",
      "type": "string"
    },
    "body": {
      "type": "string"
    },
    "run_ids": {
      "items": {
        "minLength": 1,
        "type": "string"
      },
      "type": "array"
    }
  },
  "required": [
    "id",
    "project_id",
    "experiment_id",
    "title",
    "created_at",
    "body",
    "run_ids"
  ],
  "type": "object"
}
```

## 七张表的逻辑设计

PostgreSQL。各表均以 id 为主键（PK），下列箭头表示外键（FK，默认指向 id）。实际外键类型跟随公共表。跨对象写入必须在事务中校验同项目、同模型及所属实验，能用组合外键时优先由数据库约束。历史引用禁止级联删除。文件按项目或运行隔离，数据库只存位置。

| 表 | 字段、关联与约束 |
|---|---|
| plan_versions | project_id → projects，model_version_id → model_versions，series_id，previous_version_id → plan_versions（首版为空，后续同系列），title、config JSONB、change_note、status、version、revision、saved_at。草稿 version 为空，revision 非负且每次保存递增。定版 version 为正，部分唯一索引 `UNIQUE(project_id, series_id, version) WHERE status='frozen'`。旧版只读。 |
| input_snapshots | project_id → projects，model_version_id → model_versions，conditions JSONB、seed、created_at。固定共同输入、时间范围、业务类别和成本口径。一经引用不再覆盖。 |
| experiments | project_id → projects，model_version_id → model_versions，snapshot_id → input_snapshots，status、created_at、finished_at。parent_experiment_id → experiments，single_change JSONB。普通实验两者均为空，复验两者均非空，禁止自指。记录唯一变量的路径、原值和新值，核对其余条件保持一致。 |
| runs | experiment_id → experiments，plan_version_id → plan_versions，status、engine_run_id、run_dir、replay_path、failure_reason、started_at、finished_at。`UNIQUE(experiment_id, plan_version_id)`。每个定版方案一条运行，模型与实验一致，共用实验快照。 |
| run_metrics | run_id → runs，metric_key、time_bucket、business_category、value NUMERIC、unit、sample_count、calculation_basis、missing_reason。按 `(run_id, metric_key, time_bucket, business_category)` 唯一，维度非空，汇总使用约定的全量桶。样本数非负。value 为空时必须有非空白原因，有值时原因置空。 |
| findings | experiment_id → experiments，run_id → runs，evidence_ref JSONB（任务、环节、事件编号或回放位置），content、kind、created_at。运行须属于本实验，区分观测事实、助手解释和预估。 |
| reports | project_id → projects，experiment_id → experiments，title、body、run_ids、created_at。索引 `(project_id, created_at DESC, id DESC)`。正文和引用按保存时冻结，数字来自运行指标，解释和预估单独标注。 |

- 七表范围内，reports.run_ids 是运行主键数组。PostgreSQL 普通外键不能逐项约束数组。保存时逐项校验 runs.id 存在且属于该实验，保留被引用运行。若需逐条数据库外键，另议关联表。
- 提交实验立即返回编号。实验状态为 queued、running、completed、failed、partial_failed。单条运行失败保留原因，其他运行继续，全部终止后按成功和失败数量汇总。比较指标覆盖响应时长、解决率、人工操作量、相对基线人工负荷、运营成本。缺事件、单价或有效分母时返回缺失原因，不能填零。
