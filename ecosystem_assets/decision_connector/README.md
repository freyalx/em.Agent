# 沙盘复核 MCP 连接器

允许 MCP 客户端在一个已授权的 em.Agent 项目中读取实验、模型、对照与复核证据，或准备一份待确认的单因素复验方案。使用 stdio，连接器只向本机回环地址发出 GET 请求，关闭环境代理与重定向。

## 环境与接入

使用 Python 3.12，在本目录运行 `python -m pip install -r requirements.txt`。由宿主启动已授权的本机 API，再由 MCP 客户端启动连接器。以下是 `mcpServers` 配置模板，示例假定客户端工作目录为本目录，命令指向已安装依赖的 Python。

```json
{
  "mcpServers": {
    "em-decision-review": {
      "command": "python",
      "args": ["connector.py"],
      "env": {
        "EM_LOCAL_PORT": "8000",
        "EM_PROJECT_ID": "demo"
      }
    }
  }
}
```

若客户端工作目录不同，将 `args` 改为实际脚本路径。`EM_LOCAL_PORT` 为本机 API 端口，默认 8000，有效范围 1 到 65535。`EM_PROJECT_ID` 为必填的已授权项目编号。必填的 `EM_SESSION` 由宿主从私密存储注入子进程环境，不写入 JSON 配置、日志或对话。请核对客户端是否转发该变量。每个进程仅供当前登录人和当前项目使用，退出或切换项目后关闭进程。

## 工具调用

请求为 MCP `tools/call` 的 `params` 对象。下表给出完整入参及返回对象中的主要字段。四个查询透传宿主 JSON，实际响应可含其他业务字段。[调用样例](examples/sample_calls.json) 提供五组精简合成请求、响应和一次跨项目拒绝。

| 工具 | 必填 arguments | 响应与用途 |
|---|---|---|
| `list_experiments` | `{}` | `items[]` 含实验 id、项目、模型版本与状态，`total`、`page`、`page_size` 表示分页。先从此处取得实验编号 |
| `get_business_model` | `model_id` 字符串 | `project_id`、`content`（含 capacities）、`plan_checks`（按方案编号组织 config、valid、issues） |
| `get_comparison` | `experiment_id` 字符串 | `experiment_id`、`project_id`、`summary[]`、`trends[]`、`category_breakdown[]`、`stage_distribution[]` 等对照指标 |
| `get_evidence` | `experiment_id` 字符串 | `experiment_id`、`status`（verified 或 returned）、`rule_sources[]`、`feedback[]`、`checkpoints` 与复算依据 |
| `prepare_retest` | `experiment_id`、`plan_id`、`role_id` 为字符串，`capacity` 为正整数 | `status="draft"`、`requires_confirmation=true`、`experiment_id`、`proposal`，其中 `single_change` 记录路径、原值、新值和理由 |

例如，将已完成实验中 staff 岗位从 2 人调整为 3 人，客户端发送以下参数。

```json
{"name":"prepare_retest","arguments":{"experiment_id":"one","plan_id":"p","role_id":"staff","capacity":3}}
```

返回的工具数据如下。

```json
{
  "status": "draft",
  "requires_confirmation": true,
  "experiment_id": "one",
  "proposal": {
    "base_plan_version_id": "p",
    "compare_with_source": true,
    "single_change": {"path": "role_capacities.staff", "old_value": 2, "new_value": 3, "reason": "评估岗位人数变化"}
  }
}
```

## 权限与拒绝条件

项目、模型和实验编号只接受 1 至 120 位字母、数字、下划线或连字符。列表限定当前项目，模型和实验先核对项目归属。跨项目请求在返回业务证据前被拒绝。服务端仍需校验会话及资源权限。方案必须属于本次已完成的实验，岗位必须存在且人数有变化。未知资源、无效路径和未授权请求产生工具错误，客户端不应将错误当作空报告。

连接器没有写入接口，不自动扣费、不启动实验。只有用户回到平台核对并明确确认后，平台才能执行复验。

## 独立自测

```sh
python -m pip install -r requirements.txt pytest
pytest -q test_connector.py
```

测试只使用合成会话与临时回环 HTTP 服务，不需要真实平台凭据。需要允许绑定本机临时端口。预期五个工具均返回样例中的数据，越权和非法路径被拒绝。

采用 [MIT 许可证](LICENSE)。
