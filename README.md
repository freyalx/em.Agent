# AI 入企沙盘

从业务问题开始，上传制度和工单资料，核对业务模型，再对比 AI 与人工的分工方案。右侧助手在五个页面间保留对话。涉及修改时，先看建议，采纳后再写入草稿。

![提出问题和右侧助手](docs/preview/topic.png)

[业务建模](docs/preview/model.png) · [方案共创](docs/preview/plans.png) · [模拟对比](docs/preview/compare.png) · [追因复盘](docs/preview/review.png)

## 本机运行

使用 Python 3.12、Node.js 22.12 以上版本和两个 PowerShell 窗口，均从仓库根目录开始。首次体验用本机 SQLite、离线助手和演示执行器，不需要模型密钥。

**窗口一启动后端**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
$env:PYTHONUTF8 = "1"
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

**窗口二启动前端**

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

打开 [本机工作台](http://127.0.0.1:5173)，注册后点击「创建客服示例」。该操作会在当前账号下创建一份虚构资料、一个已确认模型和三份方案。到「方案共创」核对第三份草稿并定版，再到「模拟对比」选择基线并开始对比。「追因复盘」可以对照任务记录保存发现和报告。报告从「我的」重新打开。

## 开启真实助手

仅在受信任的个人电脑上使用本机 CLI。先确认 `codex login status`，再在窗口一设置下列变量，重新运行启动后端的命令。

```powershell
$env:EM_LLM_PROVIDER = "codex_cli"
```

可在 [健康检查](http://127.0.0.1:8000/health) 查看当前模式。CLI 返回完整回复，逐段输出用 `http` 模式。只用获准发送给模型的资料。模型选择与执行引擎相互独立，`mock` 的对比结果仅供流程演示。

## 测试与协作

- 在仓库根目录执行 `.\.venv\Scripts\python.exe -m pytest -q`。PostgreSQL 集成测试需要专用的 `TEST_POSTGRES_URL`。无符号链接权限的 Windows 环境可在 WSL 跑全套。
- 运行 `.\.venv\Scripts\python.exe backend/checks/live_codex.py` 会通过真实 Codex CLI 处理脚本生成的虚构制度并消耗账户额度。该检查独立于自动化测试，使用临时库，回答会因模型而异。
- 前端使用 Vue 3、TypeScript、Vite、Vue Router 和 Pinia。进入 `frontend` 后执行 `npm.cmd run build`。浏览器测试使用本机 Chrome，先将 `$env:EM_E2E_PYTHON = (Resolve-Path ..\.venv\Scripts\python.exe).Path`，再执行 `npm.cmd run test:e2e`。测试使用独立端口、临时数据库和离线助手。
- [开发公约](docs/项目开发公约.md) · [配置、接口及验收](docs/后端实施与验收.md) · [完整 OpenAPI](docs/openapi_workspace.json) · [③④⑤交接手册](docs/handoff_to_partner.md)
