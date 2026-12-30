# 沙盘复核连接器

Agentic Hub 市场包 `decision-connector`（0.1.0）在本机通过 stdio 提供 5 个 MCP 工具。它只向回环地址发出 GET 请求，关闭环境代理与重定向。每个进程仅供一个登录用户的一个已授权项目使用。

## 安装与授权

1. 将 `decision-connector-0.1.0.zip` 解压到独立目录。在该目录使用 Python 3.12 的虚拟环境，执行 `python -m pip install -r requirements.txt`。
2. 启动已授权的本机 em.Agent API。宿主按 [manifest.json](manifest.json) 读取 [token-schema.json](token-schema.json)，从私密存储取得会话，按下表向子进程注入变量。实际值只在运行时提供，保留 [mcp.json](mcp.json) 中的占位符。不要把会话写入配置、日志、命令行或对话。
3. 在 MCP 客户端加载 `mcp.json` 中的 `em-decision-review` 服务。以解压目录作为工作目录，确保 `python` 指向已装依赖的环境。相对启动命令为 `python -B -u connector.py`。标准输出仅用于 JSON-RPC。
4. 初始化后用 `tools/list` 核对下列工具，再用 `tools/call` 读取数据。若提示会话失效，重新授权并重启服务。用户退出或切换项目时关闭旧进程。

| 宿主注入占位符 | 是否必填 | 取值与缺失处理 |
|---|---|---|
| `${EM_SESSION}` | 是，敏感 | 当前登录用户的会话。缺失、空白或未替换时拒绝调用 |
| `${EM_PROJECT_ID}` | 是 | 已授权的项目编号。缺失、空白或未替换时拒绝调用 |
| `${EM_LOCAL_PORT}` | 否 | 本机 API 端口，1 至 65535。未传、留空或未替换时使用 8000 |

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
python -m pytest -q test_connector.py
```

在解压目录执行。测试使用临时回环 HTTP 服务和进程内生成的合成会话，需要允许绑定本机临时端口。自测检查清单、占位符与字段映射，并按实际配置拉起 stdio 子进程，核对五个工具的样例结果。缺少必填项时不发送请求，会话过期、跨项目和非法路径均被拒绝。

采用 [Apache 2.0 许可证](LICENSE)。
