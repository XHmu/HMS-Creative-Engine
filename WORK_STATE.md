# WORK_STATE（更新：2026-12-31）

- 分支 `dev/trae-review-workbench`，工作区 `D:\Documents\HMS-Creative-Engine\Development-TRAE`。版本以 Git 查询为准：`git rev-parse HEAD`/`git log -1`，短哈希不作准。最近查询 2026-12-31：HEAD=`98caf0dc4dbf7d39804c68d989c728483863c5df`，`git log -1` = `fix(work-004): 模块1分类点击补滚动到视口 + 阶段三核对清单`。
- 已完成：阶段一～十六（审核工作台/资料库、晋升只读预演与审批门禁、映射 registry、决策码、promotion_audits 合同、Canon 规范、canon_status、15 项裁决）；WORK-001（候选编辑/导入 lossless JSON 编解码）；WORK-002（前端检测/启动/切换正式与临时环境，固定白名单 formal/temp，18094/18095 e2e 避开 18082）；WORK-003 第一步（losslessJson 重写、切换前目标身份验证）；WORK-003 主体（资料库分类浏览/搜索/归档/编辑/历史/回滚 + 审核工作台，修 open 迟到重挂载竞态，新 e2e 4 项，60 项回归通过）；**WORK-004（对照 HMS-PARALLEL-003 合同核对阶段三模块1/2/3，功能均落地；补齐模块1 §2.4 分类点击滚动到视口的前端缺口 + 定向测试，重建 dist；产出 docs/review/HMS-WORK-004/核对清单.md；记录 1 项非阻塞测试覆盖缺口与 2 项待后续阶段的待决项）**。
- 安全：门禁与合同全保留；正式库 `data\hms.db` 只读（mtime 2026-12-26 未变，28 表、user_version=8、无 promotion_audits），未迁移未写入；未改锁定 Schema 9；未动 docs 历史归档；e2e/定向测试用隔离临时 HMS_DATA_DIR 与独立端口（18101–18105），不碰 18082/共享 HMS-Temp-Data\hms.db。
- 主线：暂停扩展认证/角色/复杂审批；优先产品开发（TASK_QUEUE WORK-001～005）。暂停项：正式迁移（待 owner 书面批准）；Codex 暂停；在线升级/真实认证/外部查询/自动推进关闭。
- 下一步：HMS-WORK-005（人物成长模拟与可视化二设编辑器，按已批准设计进入，设计未定部分先交 ChatGPT 决策）。阻塞：无（阶段三晋升流与正式库 Schema9 升级留待后续阶段/owner 批准，不阻塞当前队列）。
- 工作流：短会话、只读必要文件、定向测试优先、精简交接、提交推送；见 AGENTS.md/TASK_QUEUE.md/DECISIONS.md。

## HMS-FILESYSTEM-002 迁移收尾（2026-12-31）
- 已建立 `Source` 集成入口、`Development-Codex`、`Development-TRAE` 独立 Git 元数据，三个工作区的 Git common-dir 均为自身 `.git`。
- 正式库 `data\hms.db` 未写入。Pilot 批次移至 `Staging\batches\pilot-001-100`，开发验收库移至 `Runtime\DevData\Codex\acceptance-data`。
- 环境切换增加本机跨端口健康响应读取，并校验 `version`、`mode`、`data_mode`。真实浏览器验证受 Playwright 浏览器可执行文件不可用阻塞，后端定向验证通过。
- Source 完整回归使用 TRAE 现有验证解释器执行 461 项，非浏览器逻辑通过，浏览器相关 37 项因浏览器可执行文件缺失失败。WORK-005 仍暂停。

## HMS-FILESYSTEM-003 CodeBuddy 工作区初始化与收尾（2027-01-01）
- 建立 `Development-CodeBuddy` 独立 Git 仓库（继承 Source 本地 `5d8c18e` 基线，分支 `dev/codebuddy-development`，origin 指向 GitHub），独立 `.venv`、`frontend/node_modules`、`Runtime\DevData\CodeBuddy`、测试端口 18110/18111。
- 环境切换补齐 `data_dir` 身份校验与冷启动就绪确认，跨源仅放行只读 `/api/health`，修正正式环境 e2e 构造（隔离 shared 沙箱库）与过时数据库目录文案；重建 dist（`index-CRflO7Sz.js`）。
- 审阅包脚本排除 `.git`/WAL/SHM/凭据/历史报告等，附提交清单、差异、测试结果与完整性校验。37 项定向测试（含真实 Chromium 5 项）通过；正式库 `data\hms.db` 只读未变。
- 集成修复：`config.workspace_dev_data_dir()` 统一 `start_temp.bat`/`preview.bat` 与 `environment.py` 的隔离目录规则，移除公共 BAT 中的 `CodeBuddy` 硬编码；`preview.bat` 统一走 `start_temp.bat`（temp + custom 一致）。新增工作区路径隔离回归与真实 BAT 冷启动验证；正式库未启动未修改。

## HMS-NIGHT-004 任务 A 前端视觉样式统一（2027-01-01）
- 能力导入、副职业、原著资料导入表单统一到现有 `.form`/`.upload` 视觉体系；新增领域 `fieldset` 重置、堆叠表单与操作区、文件名、焦点与禁用状态样式；能力/副职业/原著候选文件选择统一为按钮式上传控件。
- A4 有限修复：职业路线导入文件按钮与检查器表单控件样式；原著审计历史恢复文件按钮样式。
- 重建 dist（`index-BHS4bxgs.js`/`index-Da2KAstH.css`）；真实 Chromium 验证三页面样式与交互通过，截图位于 `Runtime\TestTemp\CodeBuddy-night-004\A-styles`；既有副职业、人物+原著、职业路线 UI 脚本功能断言 PASS（Windows 临时目录 `.hms.lock` 清理退出码非 0 为测试环境清理问题）。

## HMS-NIGHT-004 任务 B 资料库与审核工作台可用性完善（2027-01-01）
- 修复明确缺陷：`get_staging_asset_v2` 改用精确 asset_id 查询，避免子串/通配符匹配返回其他资产 404；v2 实体与 staging 搜索转义 `%`/`_` 为字面量；前端临时审核资产无修订时以 expected_revision=0 提交、加载失败显示可见错误；观察证据切换时清理来源详情并显示来源详情加载失败；`IDENTITY` 补 `legacy_unresolved` 中文标签与筛选项；资料库新增资料操作递增 openReq，保存完成按导航令牌避免迟到响应覆盖当前页面。
- 重建 dist（`index-Blg_QYQY.js`）；验证：Schema9 v2 HTTP 21 项 OK、Mock Chromium UI 26 项 OK、真实 Chromium e2e (work003 4 项 + schema9 9 项) 均 OK；修复既有 overview 测试 strict-mode 选择器歧义。

## HMS-NIGHT-004 任务 C 现有人物成长功能完善（2027-01-01）
- 修复明确缺陷：按章节状态 `state_at` 职业未按移除事件过滤且事件顺序校验方向与倒序返回相反；人物能力筛选类别将装备映射/技能过滤修正；成长能力卡片改为取获取事件证据（生命周期/来源不再被后续升级事件覆盖）；章节成长时间线与成长/快照面板通过引用版本联动刷新、显示中文事件类型并增加加载失败提示。
- 重建 dist（`index-B31hxEf2.js`）；验证：后端 12 项定向测试 OK（含新增状态重建回归）、真实 Chromium `test_character_ui` PASS、自定义真实浏览器验证能力筛选/生命周期/时间线刷新 PASS。
