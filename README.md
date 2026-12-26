# HMS Creative Engine — Foundation 0.2.2

《超神机械师》同人创作辅助系统：本地优先，中文界面，原著与二创统一管理且区分来源。

## 数据与程序分离（0.2.2）
将版本目录放在名为 HMS-Creative-Engine 的总目录下，单层或解压产生的双层同名版本文件夹均可：
```
HMS-Creative-Engine/
  data/
    hms.db
    backups/
  HMS-Creative-Engine-0.2.2/
    start.bat
    frontend/dist/
  Historical Version/
    HMS-Creative-Engine-0.2.0/
```
首次使用公共数据目录时，按《升级说明.md》执行一次 tools/prepare_shared_data.py。旧资料通过 SQLite backup 只读复制，旧库及旧备份保留。仅全新项目允许明确使用 --new 初始化。公共数据库缺失时拒绝启动，不在版本内自动新建数据。后续兼容版本共用此目录，无须重复复制。

## Windows 启动
需要 Python 3.12 和 Python Launcher。双击 start.bat；首次安装固定后端依赖需要网络。前端自带 dist，平时不需要 npm。浏览器在服务就绪后打开 http://127.0.0.1:8000，关闭请 Ctrl+C。系统设置显示实际数据目录和模式；/api/health 返回程序版本、数据库结构版本、数据路径及模式。

HMS_DATA_DIR 可显式覆盖为绝对路径，用于独立测试/自定义数据目录；普通正式运行不要设置该变量。设置该变量时允许显式创建空测试库。未设置时必须位于指定总目录下且公共 hms.db 已准备好。不得用旧版 0.2.0 或更早程序直接打开升级后的公共库；旧版保留原来独立的数据库。

## 功能
- 人物、职业、技能、装备、别名、筛选、归档；中文界面。
- 章节和字段级证据、资料关联、历史版本与回滚差异预览。
- 整库 JSON 导入/导出、独立 SQLite 手动和每日自动备份、恢复前安全快照。
- SQLite WAL、进程锁、完整性验证、候选库迁移与恢复；0.2.2 保留 schema version 3。
- 原著资料及人物属性计算、职阶、规则覆盖仍待后续版本。

## 开发和测试
Git 标签 v0.2.0 / v0.2.1 / v0.2.2。数据库、备份、依赖缓存均不随发布包分发。
前端构建：在 frontend 执行 npm ci、npm run build。
小版本验证受影响功能；主要命令：
```
python -m unittest discover -s tests -p test_shared_data.py -v
python -m unittest discover -s tests -p test_safety.py -k test_copy_upgrade_with_wal_and_no_overwrite -v
python tests/test_storage_ui.py
```
第三项需 Playwright/Chromium，端口 8000 空闲；可设置 CHROMIUM_PATH。
大版本可运行全部既有测试。测试数据库均独立，不使用真实资料。更多见《测试报告.md》。
