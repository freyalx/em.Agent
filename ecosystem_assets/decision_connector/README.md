# 沙盘复核连接器

在已授权的本机启动 em.Agent 后，使用独立 Python 3.12 环境安装 `pip install -r requirements.txt`，由 MCP 客户端通过标准输入输出启动 `python connector.py`。只访问本机回环地址，关闭重定向和环境代理。

进程环境设置 EM_LOCAL_PORT（默认 8000）、EM_PROJECT_ID、EM_SESSION。会话由宿主通过私有环境注入，不写入配置文件、日志、样例或对话。连接器进程仅供当前登录人使用，切换项目或退出登录后应关闭。

先用 list_experiments 取得本项目实验编号。用 get_business_model 读取模型，get_comparison 读取对比，get_evidence 取回独立检查结果。prepare_retest 只接收已完成实验、方案、岗位和新人数，返回单项修改草案。需要用户回到平台检查并明确确认，连接器没有写入接口。其他项目、未知资源和非法编号会被拒绝。

安装 pytest 后运行 `python -m pytest -q test_connector.py`。测试使用合成会话和临时本地服务，覆盖五个工具、跨项目拒绝与非法路径。依赖 MCP Python SDK 与 httpx，打包时不含第三方代码。
