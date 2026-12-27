# HMS 开发环境恢复

`.venv` 丢失或损坏时运行 `scripts\restore-dev.ps1`。恢复器只使用系统 Python 3.12.10，不依赖损坏的 `.venv`。检测到损坏环境时会先改名为 `.venv-broken-YYYYMMDD-HHMMSS`，再创建新环境。新环境安装现有 requirements 文件并运行 pip check。

网络故障先运行 `scripts\check-network.ps1`，检查系统代理、环境代理、本地 12450 端口、GitHub、PyPI 和 npm registry。恢复器不会修改系统 PATH 或代理，也不会删除项目目录外文件。网络不可用时应记录失败并稍后重试，避免无限下载重试。
