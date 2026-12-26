# HMS Creative Engine — Foundation 0.2.1

《超神机械师》同人创作辅助系统：本地优先，中文界面，原著与二创统一管理且区分来源。无预填原著数据。

## 启动（Windows）
需要已经安装 Python 3.12（推荐 3.12.10）及 Python Launcher。双击 start.bat；首次创建本目录的 .venv 并安装固定版本后端依赖，需要访问 Python 包仓库。后续版本匹配时不重复安装。
此包自带 frontend/dist，普通使用不依赖 npm 或 Node.js。浏览器在健康检查成功后打开 http://127.0.0.1:8000；保持启动窗口打开。Ctrl+C 停止。
旧版本占用 8000 端口时先关闭旧版。不要同时运行使用同一个数据库的多个服务。
详细升级方法见《升级说明.md》。

## 功能
- 四类资料专属字段、基本/高级分层编辑、别名搜索、归档与取消归档。
- 章节来源、整条资料和字段级证据、可信度（整条资料）、出入关系查询。
- 创建/编辑/归档/回滚保存快照；历史查看、回滚差异预览及回滚生成新版本；旧快照缺失字段不清空。
- 整库 JSON 导出/导入（导入替换全库），手动和每日自动 SQLite 快照，恢复前备份。
- SQLite 外键与 WAL、进程内写入串行、完整性检查；所有操作限本地。
- 保留原有 13 张表；旧库迁移先备份、构建并验证候选库，再发布为 user_version=3。
- 资料来源档案暂为只新增、可查阅；更正出处时新增修正来源并重新关联，以免悄悄改动历史引用。

## 目录
- backend/app/main.py：FastAPI、Pydantic 请求模型及业务完整性检查；backend/app/services/storage.py：迁移、备份、候选数据库和进程锁。
- backend/schema.sql：初始化/兼容表定义；原 0.1.1 ORM 定义保留在 docs/legacy-0.1.1 中仅作参考。
- frontend/src：React + TypeScript 源码；frontend/dist：已经构建好的前端。
- tests：API 测试、重启测试、真实浏览器测试。
- data/hms.db：程序运行后自动生成；data/backups/：备份，在压缩包中不含个人资料。
- launcher.py：本地服务与浏览器启动；start.bat：Windows 入口。

## 开发者
前端重新构建：进入 frontend，执行 npm.cmd ci 和 npm.cmd run build。Vite 的 CSS 类型声明已经补齐，FastAPI 挂载 /assets。
后端默认仅监听 127.0.0.1:8000。测试需要安装 httpx==0.28.1；浏览器测试额外需要 Playwright 及 Chromium（可设置 CHROMIUM_PATH 指定可执行文件）。测试使用临时独立数据库，关闭实际 HMS 后执行：
- python -m unittest discover -s tests -p test_api.py -v
- python -m unittest discover -s tests -p test_safety.py -v
- python tests/test_restart.py
- python tests/test_browser.py

## 范围说明
本版暂不计算人物面板属性；等级、阶位、属性以记录为主，成长、技能加成等在高级 JSON 中保存。未提供完整原著数值和规则，资料库为空。暂不支持世界线覆盖、选择性合并导入、图形关系网络、全文检索、源档案直接修改/删除和复杂公式计算。
SQLite 操作改用标准库直接访问，以减少后端安装依赖并统一全库导入导出及事务；保留原 SQL 表及 FastAPI/React/TypeScript 技术体系。

## 升级安全
遵照《升级说明.md》和《豆包部署验收指令.md》在独立目录升级；tools/prepare_upgrade.py 负责只读复制旧 SQLite（含已提交 WAL 数据）。不要把 v3 数据库交给旧版运行。ZIP 含 Git 基线与版本标签，不含运行数据或依赖缓存。
