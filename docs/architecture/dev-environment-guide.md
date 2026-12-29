# HMS 开发环境指南

项目固定使用 Windows Python 3.12.10。日常后端命令使用项目目录下 `.venv\Scripts\python.exe`，不要使用裸 `pip`。

首次安装运行 `scripts\setup-dev.ps1`。环境检查运行 `scripts\check-env.ps1`。统一测试入口运行 `scripts\run-tests.ps1`，它会创建临时 `HMS_DATA_DIR`。前端构建使用 `npm.cmd run build --prefix frontend`。

项目 `.venv`、`frontend/node_modules`、数据库和备份不应进入 Git。正式数据库位于上级工作区的 data 目录，开发测试不要连接它。

## 2026-12-27 验证记录

- `.venv` 使用 Python 3.12.10，FastAPI、Uvicorn、Pydantic 可导入。
- Playwright Python 尚未安装成功。通过 `.venv\Scripts\python.exe -m pip install playwright` 安装时，访问 PyPI 经本机 `127.0.0.1:12450` 代理超时，未进行无限重试。
- 未检测到 Playwright 管理的 Chromium 浏览器缓存，因此 Chromium 浏览器测试暂未验证。
- 全量 `unittest discover -s tests -v` 已在临时测试环境执行。共 26 项，其中 16 项通过、2 项失败、8 项因缺少 `httpx2` 无法导入。失败和未导入均已保留在交付记录中，不能视为通过。
- 失败的测试未访问正式数据库。测试由独立临时数据目录承载。
