# HMS 开发环境指南

项目固定使用 Windows Python 3.12.10。日常后端命令使用项目目录下 `.venv\Scripts\python.exe`，不要使用裸 `pip`。

首次安装运行 `scripts\setup-dev.ps1`。环境检查运行 `scripts\check-env.ps1`。统一测试入口运行 `scripts\run-tests.ps1`，它会创建临时 `HMS_DATA_DIR`。前端构建使用 `npm.cmd run build --prefix frontend`。

项目 `.venv`、`frontend/node_modules`、数据库和备份不应进入 Git。正式数据库位于上级工作区的 data 目录，开发测试不要连接它。
