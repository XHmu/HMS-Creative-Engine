# HMS Playwright Chromium 浏览器路径诊断

日期：2026-12-28  
项目分支：`feature/0.6.0-profession-routes`  
HEAD：`724e1cbbb0b3280a4ac0b14b84c466a46f6de374`

## 检查结果

- Python 解释器：`D:\Documents\HMS-Creative-Engine\HMS-Creative-Engine-0.6.0\.venv\Scripts\python.exe`
- Playwright：1.66.1，使用项目虚拟环境导入
- `PLAYWRIGHT_BROWSERS_PATH`：原进程未设置
- 用户级浏览器目录：`C:\Users\XHmu\AppData\Local\ms-playwright`
- 用户级目录包含 `chromium-1260\chrome-win64\chrome.exe`
- 用户级目录包含 `chromium_headless_shell-1260\chrome-headless-shell-win64\chrome-headless-shell.exe`

## 根本原因

Codex 执行进程的 `LOCALAPPDATA` 被重定向到隔离目录：

```text
C:\Users\XHmu\AppData\Local\Packages\openai.codex_...\AC\#!sandbox....
```

因此 Playwright 默认计算出的 `chromium.executable_path` 也指向隔离目录中的 `ms-playwright`。该目录与 Windows 用户实际缓存目录不是同一个位置，且在后续独立进程中不可持续访问，所以出现 executable 不存在和 headless shell 不存在的错误。测试脚本本身没有覆盖或修改浏览器路径，只是读取可选环境变量 `CHROMIUM_PATH`。

使用系统 Edge 不是本次修复方案。此前 Edge 启动失败属于 Playwright 与 Edge 进程管道的兼容环境问题。

环境检查脚本现在验证该稳定缓存目录，统一测试脚本在当前进程设置 `PLAYWRIGHT_BROWSERS_PATH` 和 `CHROMIUM_PATH`，不会写入 Windows 全局环境变量。

## 修复方式

只对当前测试进程设置以下变量，没有修改 Windows 全局环境变量：

```powershell
$env:PLAYWRIGHT_BROWSERS_PATH = 'C:\Users\XHmu\AppData\Local\ms-playwright'
$env:CHROMIUM_PATH = 'C:\Users\XHmu\AppData\Local\ms-playwright\chromium-1260\chrome-win64\chrome.exe'
```

该路径存在且可访问。没有重新安装、升级或删除 Playwright/Chromium。

## 浏览器复验

两项现有脚本均使用项目 `.venv`，后端服务监听 `127.0.0.1:8000`，每项测试自行创建临时 `HMS_DATA_DIR`，结束时清理临时目录：

| 测试 | 结果 |
|---|---|
| `tests/test_browser.py` | 通过，`PASS: Chromium UI workflows, no page errors` |
| `tests/test_storage_ui.py` | 通过，`PASS: actual data directory and mode in browser` |

## 结论

Chromium 安装完整，Playwright 可以启动 Chromium。失败原因是 Codex 隔离进程的 `LOCALAPPDATA` 与 Windows 用户缓存路径不同，而不是业务代码或浏览器测试断言错误。后续在此类隔离环境运行时，应在测试进程级显式设置稳定的 `PLAYWRIGHT_BROWSERS_PATH`，并将 `CHROMIUM_PATH` 指向该目录下的 Chromium 可执行文件。

正式 SQLite 数据库未访问、复制或修改。本次未修改业务代码、测试断言、Git 配置或全局环境变量，也未提交代码。
