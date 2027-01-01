# WORK_STATE（更新：2027-01-01）

- 分支 `dev/toolchain-001-r1`，工作区 `D:\Documents\HMS-Creative-Engine\Development-TRAE`。版本以 Git 查询为准：`git rev-parse HEAD`/`git log -1`，短哈希不作准。最近查询 2027-01-01 11:28 +08:00：交付 HEAD=`151c42fd6bef8ef3a175b4b621d9ba7c5e0da71e`，`git log -1` = `docs(toolchain-001-r1): 精简 AGENTS.md 至 ~2.7KB，工具详情移入 scripts//tools/ README`；本状态记录为其后追加提交。Source 集成 `dev/parallel-001-integration` HEAD=`0c8eff630a31632b4b8e88c388ea63eb9e42b54a`（已普通推送，fast-forward 6d32fd9..0c8eff6）。
- 已完成：阶段一～十六（审核工作台/资料库、晋升只读预演与审批门禁、映射 registry、决策码、promotion_audits 合同、Canon 规范、canon_status、15 项裁决）；WORK-001（候选编辑/导入 lossless JSON 编解码）；WORK-002（前端检测/启动/切换正式与临时环境，固定白名单 formal/temp，18094/18095 e2e 避开 18082）；WORK-003 第一步（losslessJson 重写、切换前目标身份验证）；WORK-003 主体（资料库分类浏览/搜索/归档/编辑/历史/回滚 + 审核工作台，修 open 迟到重挂载竞态，新 e2e 4 项，60 项回归通过）；**WORK-004（对照 HMS-PARALLEL-003 合同核对阶段三模块1/2/3，功能均落地；补齐模块1 §2.4 分类点击滚动到视口的前端缺口 + 定向测试，重建 dist；产出 docs/review/HMS-WORK-004/核对清单.md；记录 1 项非阻塞测试覆盖缺口与 2 项待后续阶段的待决项）**。
- 安全：门禁与合同全保留；正式库 `data\hms.db` 只读（mtime 2026-12-26 未变，28 表、user_version=8、无 promotion_audits），未迁移未写入；未改锁定 Schema 9；未动 docs 历史归档；e2e/定向测试用隔离临时 HMS_DATA_DIR 与独立端口（18101–18105），不碰 18082/共享 HMS-Temp-Data\hms.db。
- 主线：暂停扩展认证/角色/复杂审批；优先产品开发（TASK_QUEUE WORK-001～005）。暂停项：正式迁移（待 owner 书面批准）；Codex 暂停；在线升级/真实认证/外部查询/自动推进关闭。
- 下一步：HMS-WORK-005（人物成长模拟与可视化二设编辑器，按已批准设计进入，设计未定部分先交 ChatGPT 决策）。阻塞：无（阶段三晋升流与正式库 Schema9 升级留待后续阶段/owner 批准，不阻塞当前队列）。
- 工作流：短会话、只读必要文件、定向测试优先、精简交接、提交推送；见 AGENTS.md/TASK_QUEUE.md/DECISIONS.md。

## HMS-TOOLCHAIN-001-R1 工程工具修复、统一集成与共享（2027-01-01）
- 分支 `dev/toolchain-001-r1`（从 `origin/dev/parallel-001-integration` @ `6d32fd9` 新建，不带 TRAE 历史业务提交）。仅修改 `Development-TRAE` 与 `Source` 的工具/文档，未动正式库/RAW/合同/Git 元数据。
- 修复 `tools/git-sync.ps1`：推送安全检查与实际推送分支不一致——仅推送当前分支，`-Branch` 与当前分支不一致 fail-closed 拒绝（exit 5）；RequireSafePush 针对实际待推送分支/提交对象，无上游新分支以与 origin 默认分支 merge-base 为基线，禁止路径扫描限定 base..Target，无法判定基线/解析提交时拒绝（exit 5）。保留既有兼容修复（BOM/Invoke-Git/无上游容错/status exit 0）不回退。提交 `aca6501`。
- 修复 `tools/package_codex_review_bundle.py`：显式 include 子目录路径缺陷——每个 --include resolve 到真实路径后校验仍在允许根内（捕获 symlink 逃逸）、不含敏感目录段、后缀允许集，不满足非零退出+明确原因不静默跳过；manifest/zip 保留子目录路径。提交 `6249680`。
- 文档：`AGENTS.md` 精简至 2769 字节（原 toolchain-001 为 8432），工具参数/依赖/限制移入 `scripts/README.md` 与 `tools/README.md`；删临时验证记录与本机硬编码路径。提交 `151c42f`。
- 测试：定向 11 项（test_git_sync_push 5 + test_package_codex_review_bundle 6），Development-TRAE 与 Source 各跑一遍，均 10 通过 + 1 跳过（symlink 需本机管理员权限），exit 0，无失败。
- Source 集成：cherry-pick 上述 3 个工具/文档提交到 `Source` 的 `dev/parallel-001-integration`（HEAD `0c8eff6`），定向测试通过后普通推送（fast-forward，未合并 main、未 force push）。
- 审阅包：`D:\Documents\HMS-Creative-Engine\HMS-Temp-Data\HMS-TOOLCHAIN-001-R1-review-bundle-20270101.zip`，790159 字节，SHA256=`504f41330c2186daffc6c2713eb5d0a7318763982e3be547f30d4aaa46b6bd28`（245 条目，0 敏感泄漏）；SHA256SUMS 同目录。
- TRAE 本轮 tokens（只读 `~/.trae/cli` sqlite）：`state_5.threads.tokens_used`=4,276,594；`logs_2.total_usage_tokens` 36 回合合计 3,151,553（单回合最大 103,873）；无 input/output/cached 分项、无积分换算字段，如实记录不推算；协调侧消耗由协调助理汇报。公共用量脚本在 `D:\Documents\HMS-Creative-Engine\Automation\usage-stat\usage.ps1`。
- 阻塞：无。未启动 WORK-005，未扩展范围。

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

## HMS-NIGHT-004 任务 D 职业体系与可视化编辑器完善（2027-01-01，核查无改动）
- 授权范围全项核查未发现需修复的明确功能缺陷，无代码改动；后端定向 11 项 OK；真实 Chromium：既有路线编辑器/副职业 UI + 新增联动与交互探针（人物面板获得职业/升级/互斥分支选择/历史规则版本加载、路线编辑器多选连线/撤销重做/节点复制删除/方向阶段分配/网格缩放/保存重载）PASS。
- 任务 C 提交 48eef68 补推成功（94dadd0..48eef68）。
- 记录非缺陷改进项：人物面板职业路径显示 stage_key 而非职阶名称（数据与计算正确），留待外部 ChatGPT 评估。

## HMS-NIGHT-004 任务 E 技能专长装备及副职业完善（2027-01-01，提交 baff80d）
- 修复 3 项实证缺陷：①能力批量导入 payload 混入本地文件名，被 Batch extra=forbid 拒绝，预览/写入整体 422（改为仅提交 format/content/commit）；②编辑已有技能/专长/装备定义必 409（列表接口无 revision_token，改为保存前拉详情取版本）；③换文件后旧预览报告残留未清空（与副职业导入器对齐）。
- 重建 dist（`index-CuG91UQw.js`）；验证：后端定向 9 项 OK；真实 Chromium 新增探针 + 既有副职业/人物面板 UI PASS。

## HMS-NIGHT-004 任务 F 核心链路联调与最终集成（2027-01-01，提交 9845d7c）
- 修复核心链路实证缺陷：职业详情页保存成长配置后 revision 前进，同页路线编辑器保存路线必 409 且无草稿机制；对该版本冲突取最新 revision 重试一次，仍提交当前编辑的完整路线图，成长/副职业修改由后端保留路径继承。
- 核心创作链路端到端（真实 Chromium、联调模拟数据）：建立人物→成长配置 V1→成长预览→路线模板保存→获得职业→升级→技能定义+获取事件→装备批量导入获取记录→能力筛选→章节时间线→属性计算明细含职业成长 trace，PASS；既有路线编辑器 UI 复跑 PASS。
- 最终集成：Source `dev/parallel-001-integration` 由 8a2daca 快进至 9845d7c（干净快进）；dist（`index-BzD9KwtN.js`）随最新源码提交一致；两分支均已推送 GitHub；全量回归 484 项 OK (skipped=1)；正式库 `data\hms.db` 回归前后 SHA256/大小/mtime 一致、端口 8000 无监听。
- 审阅包：`HMS-Temp-Data\HMS-NIGHT-004-CodeBuddy-review-bundle.zip`（含 DELIVERY.md、tests/summary.txt、tokens.json、正式库校验 JSON、git 提交/差异/状态与 SHA256 清单）。
