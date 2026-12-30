# 直接依赖许可证清单草稿

按已安装的竞赛环境与前端锁文件生成，含开发工具。范围仅为直接依赖，未覆盖传递依赖、SDK 自带资源、模型或外部服务条款。打包前请逐项核查随附许可和署名要求。

|范围|依赖|实际版本|许可标识|依据|
|---|---|---|---|---|
|后端|fastapi|0.168.0|MIT|wheel METADATA|
|后端|starlette|1.10.0|BSD-3-Clause|wheel METADATA|
|后端|pydantic[email]|2.13.4|MIT|wheel METADATA|
|后端|SQLAlchemy|2.0.59|MIT|wheel METADATA|
|后端|psycopg[binary]|3.3.10|LGPL-3.0-only|wheel METADATA|
|后端|alembic|1.20.1|MIT|wheel METADATA|
|后端|uvicorn|0.57.0|BSD-3-Clause|wheel METADATA|
|后端|httpx|0.29.0|BSD-3-Clause|wheel METADATA|
|后端|python-multipart|0.0.34|Apache-2.0|wheel METADATA|
|后端|pypdf|7.4.0|BSD-3-Clause|wheel METADATA|
|后端|python-docx|1.2.0|MIT|wheel METADATA|
|后端|openpyxl|3.1.5|MIT|wheel METADATA|
|后端|pillow|13.0.0|MIT-CMU|wheel METADATA|
|后端|pytest|9.1.1|MIT|wheel METADATA|
|后端|jsonschema|4.26.0|MIT|wheel METADATA|
|后端|openjiuwen|0.1.22|Apache-2.0|wheel LICENSE|
|独立仿真环境|agentsociety2|2.9.3|Apache-2.0|wheel METADATA|
|前端|@dagrejs/dagre|3.1.5|MIT|package-lock.json|
|前端|@lucide/vue|1.91.0|ISC|package-lock.json|
|前端|pinia|3.0.4|MIT|package-lock.json|
|前端|vue|3.5.47|MIT|package-lock.json|
|前端|vue-router|4.6.5|MIT|package-lock.json|
|构建与测试|@playwright/test|1.66.0|Apache-2.0|package-lock.json|
|构建与测试|@types/node|24.19.5|MIT|package-lock.json|
|构建与测试|@vitejs/plugin-vue|6.1.1|MIT|package-lock.json|
|构建与测试|prettier|3.10.3|MIT|package-lock.json|
|构建与测试|typescript|5.9.3|Apache-2.0|package-lock.json|
|构建与测试|vite|7.3.8|MIT|package-lock.json|
|构建与测试|vue-tsc|3.4.1|MIT|package-lock.json|

在项目根目录配置 EM_SOCIETY_PYTHON 后，用竞赛 API 环境执行 `python backend/checks/scan_licenses.py`。Python extras 以主发行包列示，具体二进制组件和传递依赖另行复核。
