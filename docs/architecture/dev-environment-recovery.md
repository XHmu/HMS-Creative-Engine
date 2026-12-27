# HMS 开发环境恢复

`.venv` 丢失或损坏时运行 `scripts\restore-dev.ps1`。恢复器只使用系统 Python 3.12.10，不依赖损坏的 `.venv`。检测到损坏环境时会先改名为 `.venv-broken-YYYYMMDD-HHMMSS`，再创建新环境。新环境安装现有 requirements 文件并运行 pip check。

网络故障先运行 `scripts\check-network.ps1`，检查系统代理、环境代理、本地 12450 端口、GitHub、PyPI 和 npm registry。恢复器不会修改系统 PATH 或代理，也不会删除项目目录外文件。网络不可用时应记录失败并稍后重试，避免无限下载重试。

## 当前恢复验证状态

恢复器脚本本身已提交并可从系统 Python 重新创建环境。当前机器对 PyPI 的访问仍被本地代理连接超时阻断，因此 `requirements-browser.txt` 中的 Playwright 及其 Chromium 尚未完成安装验证。恢复时应先确认 `check-network.ps1` 的 PyPI 检查通过，再运行 `setup-dev.ps1` 或 `restore-dev.ps1`，随后执行 `playwright install chromium`。
