# HMS Creative Engine — Mechanics 0.3.0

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

## B1 开发包状态（重要）
当前 B1 ZIP 是完整源码与 Git 历史包，但由于本次执行环境无法获取 npm 依赖，前端 `dist` 没有重新构建，发布包不会把旧版 dist 冒充为 B1 新界面。首次预览前必须在 Windows 工程目录执行：
```
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
```
构建完成后再使用 `preview.bat`（临时验收数据）。本包暂不用于正式公共数据库或日常部署。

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
Git 标签 v0.2.0 / v0.2.1 / v0.2.2；0.3.0 A2/B1 在 main 后续开发提交上迭代。数据库、备份、依赖缓存均不随发布包分发。
前端构建：在 frontend 执行 npm ci、npm run build。
小版本验证受影响功能；主要命令：
```
python -m unittest discover -s tests -p test_shared_data.py -v
python -m unittest discover -s tests -p test_safety.py -k test_copy_upgrade_with_wal_and_no_overwrite -v
python tests/test_storage_ui.py
```
第三项需 Playwright/Chromium，端口 8000 空闲；可设置 CHROMIUM_PATH。
大版本可运行全部既有测试。测试数据库均独立，不使用真实资料。更多见《测试报告.md》。

## Mechanics 0.3.0 职业成长

打开职业资料的「查看 / 编辑」，进入「职阶与成长」。新职业先保存资料，再创建共享属性、添加职阶和逐级成长、配置进阶分支。选择起始职阶和等级后点击「预览成长」，可在草稿上试走路线。点击「保存成长配置」单独保存规则。共享属性在创建时立即保存。原有职业资料及其历史保留，旧职业的文本成长规则不会自动转换为数值。

- 用原有资料接口创建职业。使用 `GET /api/mechanics/attributes` 查询属性 ID；`POST /api/mechanics/attributes` 可创建完整属性定义，`PUT /api/mechanics/attributes/{attribute_id}` 编辑，`POST /api/mechanics/attributes/{attribute_id}/archive` 归档。属性被职业成长引用后，内部 key 不允许修改。
- 用 `GET /api/professions/{profession_id}/mechanics` 读取职阶配置。用同一路径的 `PUT` 一次性保存整套配置，遗漏的职阶和分支会从这套配置中移除。
- 每个职阶填写独立的等级上限。逐级成长是到达该等级时获得的固定增量，可以为负数或显式为零。来源可填原有资料来源 ID。
- 进阶边指向同一职业内另一职阶，可设置前一职阶的最低等级。将互斥路线填入同一个 `choice_group`，预览时同一组最多选择一条边。未填组的进阶只检查前置职阶和等级。分支数可按职业配置。
- 向 `POST /api/professions/{profession_id}/mechanics/preview` 提交从起始职阶开始的 `path`，例如 `{"path":[{"stage_key":"starter","level":2},{"stage_key":"specialist","level":1}]}`。返回累计职业等级、已知增量、来源明细、缺少成长记录的等级和可选下一步。缺少记录的等级不会补零，预览不会写入人物档案。

最小配置示例（属性 ID 请使用属性接口返回的值）

```json
{
  "stages": [
    {
      "stage_key": "starter",
      "name": "测试初阶",
      "max_level": 2,
      "growth": [{"level": 1, "attribute_id": "替换为实际属性ID", "amount": 3}]
    },
    {"stage_key": "specialist", "name": "测试进阶", "max_level": 5}
  ],
  "transitions": [{"from_stage": "starter", "to_stage": "specialist", "required_level": 2}]
}
```

SQLite schema 当前为 6。schema 0–5 通过备份与候选库流程迁移。JSON 导出格式当前为版本 5，兼容导入版本 2、3、4、5；导入为整库替换。属性字典 B1 增加元数据及证据来源表，旧属性迁移为“无默认值”策略，不把历史 SQL 默认值 0 当作明确零。

## Character Engine 0.4.0

试用请双击 preview.bat，然后从人物资料进入章节快照、职业与成长和属性计算明细。新版使用 SQLite schema 8 及 JSON 交换版本 7。验收环境、临时库复现和正式升级约束见 docs 中的两份 0.4 文档。
