# HMS Creative Engine 0.3.0 B1 · Windows 验收报告

2026-12-26 · 供用户与 GPT 审阅

**本轮工程验收通过。** 后端 29 项通过，失败 0，错误 0，跳过 0。两套独立 Chromium 脚本都执行成功，失败 0、跳过 0。前端安装、构建、复审成功。此次验证只使用临时库。正式发布及正式资料迁移仍由用户决定。

## 先看发生了什么

最初 Windows 报告的 20 项里有模块加载失败。测试工具缺失时，程序在读取测试文件时已经中断，里面的多个用例没有被发现。补齐依赖并将重启脚本注册为正式用例后，Windows 实际发现 29 项。两次数字不能直接相减来估计修复了多少业务缺陷。

最容易被误解的是双安装测试。它本来要验证缺少公共库时程序能否给出正确提示。旧日志只显示测试客户端无法加载。现在保留原提示断言，额外核对两个安装目录解析出的路径。实测先拒绝未准备的库，再复制模拟旧库、从第一份程序写入、从第二份程序读回、核对备份，最后确认未来版本会被拒绝。完整流程通过，详见 docs/B1-logs/backend.txt 的 test_real_app_two_installations_same_data。

## 改动与隔离证据

基线 main @ e7b6453，工作分支 fix/b1-windows-tests，代码提交 589bd3e。代码差异共 14 个文件，新增 234 行、删除 190 行，含打包产物。可用 git diff --stat e7b6453 589bd3e 复核。报告和原始记录单独提交。

| 文件 | 原因和处理 |
| --- | --- |
| backend/requirements-test.txt | 引入运行清单并固定 Starlette 1.11.2、httpx2 2.18.2，解决 TestClient 加载失败 |
| backend/requirements-browser.txt | 继承后端测试清单，单独固定 Playwright 1.66.1 |
| tests/test_api.py | 原先模块导入时设置环境变量，已加载的应用可能保留旧 DB 默认参数。现在先建临时目录，直接向其中写模拟库，同时替换 DATA、DB、BACKUPS、连接入口和模式，退出时还原 |
| tests/test_safety.py | 写入前断言实际数据库等于本例临时文件。与 API 测试一起显式关闭 SQLite 连接，避免 Windows 文件占用 |
| tests/test_restart.py | 两次启动移入 unittest 方法，指定当前解释器、工程目录、临时库、UTF-8、超时及错误输出 |
| tests/test_shared_data.py | 在两个临时安装副本中启动前核对共享目录绝对路径。此测试特意去掉环境覆盖，以检验真实目录解析 |
| tests/test_browser.py、tests/test_storage_ui.py | 仅直接运行脚本时加载 Playwright。检测端口占用，并在操作页面前对照健康接口的自定义模式和临时路径，异常即中止 |
| frontend/package.json、package-lock.json | Vite 6.3.5 更新到 6.4.6，保留原插件和 TypeScript 版本 |
| frontend/dist/index.html、assets 下的 JS 和 CSS | 重新生成页面和对应资源，替换旧文件及引用 |

正式公共 data 与历史正式数据库均未访问。后端整轮额外设置随机临时 HMS_DATA_DIR，浏览器使用各自的 TemporaryDirectory。日志中出现的 HMS-Creative-Engine/data 位于 Temp 下的模拟工程。另一次先导入 test_attributes 和 test_restart 再运行 API 用例，外层临时目录前后均为空，见 order.txt。此重复验证未计入 29 项。上述依据来自测试代码、路径检查与执行记录，未做系统级文件访问追踪。

## 环境与复现

Windows、Python 3.12.10、pip 25.0.1、FastAPI 0.141.1、Pydantic 2.13.4、Uvicorn 0.52.1、Node v26.15.1、npm 11.21.3。Playwright 下载 Chromium v1260，安装记录见 chromium.txt。使用工程已有 .venv，先运行 pip install --disable-pip-version-check --retries 1 httpx2 playwright，再用 pip install --no-index -r backend/requirements-browser.txt 核对固定版本，pip check 通过。未在第二台全新 Windows 上重装。

在工程根目录用 PowerShell 执行。以下为可复现命令。新解压目录先用 Python 3.12 执行 python -m venv .venv。浏览器脚本需本地端口 8000 空闲，逐个运行。

### 后端

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -r backend/requirements-test.txt
$env:PYTHONUTF8='1'
$previous = $env:HMS_DATA_DIR
try {
    $env:HMS_DATA_DIR=(New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid().ToString()))).FullName
    & $py -B -m unittest discover -s tests -v
} finally {
    $env:HMS_DATA_DIR=$previous
}
```

本机用时 29.643 秒。包含属性字典、职业历史、升级、重启、备份恢复和共享数据保护。详见 backend.txt。

### 前端

原锁文件执行 npm.cmd --prefix frontend audit --json，报告 1 个直接依赖 Vite，最高 critical，涉及 13 条公告。其中 GHSA-p4f5-76q4-ffq7 影响 >=4.0.0 且 <6.4.6，npm 推荐同主版本 6.4.6。执行 npm.cmd --prefix frontend install -D --save-exact vite@6.4.6 --package-lock-only --no-audit --no-fund 后执行以下命令。交付包已含新锁文件。

```powershell
npm.cmd --prefix frontend ci --no-audit --no-fund
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend audit --json
```

安装 69 个包，npm 提示 esbuild 安装脚本未配置 allowScripts，构建成功。新审计 0 项，仅代表本次 npm 数据库和锁文件范围。详见 ci.txt、build.txt、audit-before.json 和 audit-after.json。

### 浏览器

```powershell
& $py -m pip install -r backend/requirements-browser.txt
& $py -m playwright install chromium
& $py -B tests/test_storage_ui.py
& $py -B tests/test_browser.py
```

test_storage_ui.txt 记录设置页面的数据模式与路径验证。test_browser.txt 记录出处、职业和人物创建、关联、历史回滚、搜索、备份、JSON 下载与导入、完整性检查和恢复，未捕获页面异常。普通 discover 仅运行后端用例，未安装浏览器依赖时仍可收集。单独运行浏览器脚本缺依赖时会明确失败。

## 请 GPT 审阅

请审阅测试隔离、共享路径断言、依赖分层和升级后的锁文件。B1 属性字典的业务行为有后端覆盖，现有浏览器脚本没有逐项覆盖属性字典编辑和归档。未对 B2、正式资料迁移或全量应用安全作出验收结论。业务代码、数据库结构和原著规则未改动。交付物为同级 HMS-Creative-Engine-B1-Windows-Review.zip，包含提交快照、报告、日志和代码补丁。原有旧版测试报告仅供历史参考。
