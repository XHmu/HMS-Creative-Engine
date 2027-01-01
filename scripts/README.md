# scripts/ — 环境检查与测试入口

权威实现位于本目录（仓库内 `scripts/`）。复用优先，不重写。各脚本顶部为参数来源。

| 脚本 | 用途 | 调用 |
|---|---|---|
| `check-env.ps1` | 检查 Python/venv/FastAPI/Uvicorn/Pydantic/Playwright 缓存/Node/npm/前端依赖/Git，并只读核对 `VERSION`、`BASELINE.json`、分支/HEAD/未提交状态与任务指定基线 | `scripts\check-env.ps1 [-ExpectedBaseline <提交或分支>]`（非 0 退出表示基线不一致） |
| `check-network.ps1` | 探测 Windows/环境代理、本地 12450 端口、GitHub、PyPI、npm 连通性 | `scripts\check-network.ps1` |
| `setup-dev.ps1` | 建 `.venv`、装 backend/requirements 与 test/browser、`npm ci`、跑 `test_api.py`、`pip check` | `scripts\setup-dev.ps1`（需联网；非必要不整跑） |
| `restore-dev.ps1` | `.venv` 损坏时备份重建并重装依赖；健康则直接退出 | `scripts\restore-dev.ps1`（需联网） |
| `run-tests.ps1` | 隔离临时 `HMS_DATA_DIR` 跑 unittest；可选 `-Pattern` 定向 | `scripts\run-tests.ps1 [-Pattern test_xxx.py]` |

## 环境说明

- Python 解释器：`.venv\Scripts\python.exe`。
- Playwright 浏览器缓存：默认 `%LOCALAPPDATA%\ms-playwright`；可用环境变量
  `PLAYWRIGHT_BROWSERS_PATH` / `CHROMIUM_PATH` 覆盖（`run-tests.ps1` 检测到缓存则
  自动注入，缺失时仅告警并跳过浏览器用例）。具体 Chromium 版本号随 Playwright 版本，
  不在此硬编码。
- 代理：本机开发代理 `http://127.0.0.1:12450`（git-sync / check-network 用）。
