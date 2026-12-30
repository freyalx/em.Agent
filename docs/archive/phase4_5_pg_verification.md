# 阶段 4.5 PostgreSQL 实机验证

2026-12-14（北京时间）在本机独立 PostgreSQL 16.10 实例完成 **7 项专测，全部通过**。启用 PostgreSQL 的全量回归 244 项通过。宿主机已有服务未登录，未对其执行建表、改配置或业务库操作。

## 两种本机环境

| 探测对象 | 结果 |
|---|---|
| 初始环境 | 未设置 `TEST_POSTGRES_URL`，PATH 未找到 `psql`、`initdb`、`pg_ctl`、`postgres` |
| 宿主默认 Unix 套接字 | 当前系统用户连接维护库，报 `connection to server on socket "/var/run/postgresql/.s.PGSQL.5432" failed: No such file or directory` |
| 宿主回环地址 | 同一用户免密连接维护库，报 `connection to server at "127.0.0.1", port 5432 failed: fe_sendauth: no password supplied`。未尝试密码，版本及建 Schema 权限未知 |
| 本次临时实例 | 仓库外编译 [PostgreSQL 16.10 源码](https://ftp.postgresql.org/pub/source/v16.10/) 并核对发行包 SHA-256。全新数据目录和空测试库，仅监听权限 0700 的私有 Unix 套接字，`listen_addresses` 为空。由非超级用户执行测试，结束后已停库 |

仓库外隔离环境使用 Python 3.12.14、pytest 9.1.1、SQLAlchemy 2.0.59、psycopg[binary] 3.3.10、FastAPI 0.168.0、Pydantic 2.13.4、Starlette 1.10.0、httpx 0.29.0。数据库和锁使用真实 PostgreSQL，仿真使用固定种子的 `MockSimulationAdapter`，鉴权、确认模型和建议卡使用测试替身。真实 AgentSociety SDK 与公共账号、助手表仍待阶段 5 联调。

## 复跑

在已装项目测试依赖和 `psycopg[binary]` 的环境中，从仓库根目录执行下列命令。将占位值替换为有建 Schema 权限的**专用测试库**，不要指向业务库。需要密码时通过本地凭据管理提供，避免写入仓库或命令历史。

```bash
TEST_POSTGRES_URL='postgresql+psycopg://<host>:<port>/<test_db>' pytest backend/tests/test_postgres_integration.py -vv --durations=0 --durations-min=0
```

[测试夹具](../../backend/tests/test_postgres_integration.py)为每项测试创建 `zpj_pg_test_<uuid>`，每个事务在当前连接上执行 `SET search_path TO "<schema>"` 并核对 `current_schema()`，再通过 `PlansBase.metadata.create_all(engine)` 建表。异常和正常退出均在 `finally` 中执行 `DROP SCHEMA IF EXISTS "<schema>" CASCADE`。专测及全量运行前后均核实测试 Schema 数为 0、`public` 表数为 0。URL 已配置但连接或权限错误时直接报错。

## 7 项 PostgreSQL 专测

下表取同一次 pytest 输出的 `call` 耗时。整套用时 2.15 秒，包含收集、建表和清理。

| 用例 | 验证结果 | 用时 |
|---|---|---:|
| `test_ddl_jsonb_and_numeric` | 通过。7 表、主外键、索引及检查约束，JSONB 与 Numeric(18,6) 跨事务回读 | 0.11 s |
| `test_postgres_checks_and_sql_null` | 通过。空运行列表、不成对的复验字段、非法缺失原因触发 23514，普通实验为 SQL NULL | 0.02 s |
| `test_restrict_foreign_keys` | 通过。运行引用方案和实验、实验引用快照、报告引用实验，删除相应父行触发 23503 | 0.02 s |
| `test_concurrent_series_freeze` | 通过。两连接持有或等待事务级 advisory lock，两个草稿得到 V1/V2，重复版本触发 23505 | 0.03 s |
| `test_locked_card_replay_and_rollback` | 通过。写卡失败回滚到原标题与修订号 3。双击 k1 经 FOR UPDATE 串行化，两次回执均为修订号 4 | 0.03 s |
| `test_worker_refund_retest_and_report` | 通过。双线程、双连接并发执行两组三方案，逐切片回读指标，查 80 条复核事件，完成单改动复验并重开冻结报告 | 0.49 s |
| `test_reports_http_contract_and_ownership` | 通过。TestClient 与接缝 C 一致，A 可读，B 列表为空且详情 404，退出后 401 | 0.12 s |

并发定版和采纳用 `pg_blocking_pids()` 确认另一会话正在等待，定版另查 `pg_locks`。种子 42、80 笔退款的 A/B/C 响应时长分别为 104.917040、144.840593、9.658884 分钟。仅将 B 的 `role_capacities.finance` 从 1 改到 4 后，复验新版本的五项汇总指标均与 C 一致。修改来源发现后，已保存的报告正文和引用保持不变。

## 回归与交付检查

| 命令或场景 | 结果 |
|---|---|
| `pytest backend/tests/test_openapi_snapshot.py` | 3 passed，1.55 s。19 个操作、6 个关键响应引用及快照逐字节一致 |
| 未设置 URL，单独运行 PG 文件 | 7 skipped，0 failed，0.79 s |
| 未设置 URL，`pytest backend/tests/` | 237 passed，7 skipped，0 failed，1 warning，20.56 s |
| 启用临时 PG，`pytest backend/tests/` | 244 passed，0 skipped，0 failed，1 warning，22.84 s |
| 另行执行[交付手册](../handoff_to_partner.md)中的 Python 代码与 JSON 示例 | 通过。5 个依赖、19 个操作、两种复验派发、报告读取、权限及 Worker 关闭均已核对，未计入 244 项 |
| 仓库外追加并发及异常清理验证 | 通过。定版和采纳各重复 10 轮。两个临时 Schema 写入同一主键后，让其中一个测试抛错，仅该 Schema 被清理，另一个仍可读取原数据。未计入 244 项 |

警告来自 Starlette 的 TestClient 使用 httpx 时发出的 `StarletteDeprecationWarning`。未屏蔽该警告。OpenAPI 快照由上列版本生成，升级 FastAPI 或 Pydantic 后请先确认差异再更新快照。
