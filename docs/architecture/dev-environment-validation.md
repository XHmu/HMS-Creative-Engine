# 开发环境恢复验证记录

日期：2026-12-27  
分支：`feature/0.6.0-profession-routes`

## 环境

- Python：3.12.10，路径为项目 `.venv\Scripts\python.exe`
- FastAPI、Uvicorn、Pydantic：可导入
- Playwright Python：未安装
- Playwright Chromium：未验证，未检测到 `ms-playwright` 浏览器缓存
- Node.js：v26.15.1
- npm：11.21.3

## 安装结果

执行 `.venv\Scripts\python.exe -m pip install playwright`。pip 多次连接本机代理 `127.0.0.1:12450` 超时，最终报告找不到可用版本。没有修改系统代理，也没有重复进行无限下载。

## 全量测试

执行 `\.venv\Scripts\python.exe -m unittest discover -s tests -v`，测试使用独立临时数据目录。

- 总数：26
- 通过：16
- 失败：2
- 导入错误：8

导入错误的共同原因是当前测试依赖缺少 `httpx2`。两个失败测试分别为 `test_restart` 和 `test_real_app_two_installations_same_data`，其子进程也在导入 FastAPI TestClient 时受到同一依赖缺失影响。此次结果不构成全量测试通过。

## 正式数据安全

本次没有连接、复制或修改正式数据库，也没有执行迁移。测试数据使用临时目录。

## 后续恢复步骤

网络可用后运行 `scripts\\setup-dev.ps1`，确认 Playwright 安装完成，再执行 `\.venv\\Scripts\\python.exe -m playwright install chromium`，最后重新运行 `scripts\\run-tests.ps1 -All`。
