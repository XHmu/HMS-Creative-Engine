# TASK_QUEUE（按优先级；每任务 300～600 字）

## HMS-WORK-001 候选编辑：嵌套 JSON 与超大数值精度保护（已完成）
问题：候选字段编辑/导入中，嵌套 JSON 字符串易被二次转义或误解析；超出 JS safe integer 的大整数（长 ID、编号等）经 JSON.parse/序列化会丢精度。要求：定位相关前端/后端读写路径并修复，保持原始文本与数值精度不丢失，不改变已锁定数据模型/正式库；补充针对性回归测试（含嵌套 JSON、大整数边界、保存-重读一致性）。验收：相关定向测试通过、前端构建通过；提交并推送 `dev/trae-review-workbench`；交接只写提交/改动/测试/阻塞/下一任务。
完成：新增 `frontend/src/losslessJson.ts`（parseLossless/stringifyLossless，超 2^53-1 整数→BigInt 往返、嵌套结构/字符串原样保留、非法 JSON 抛错），接入 App.api()/CanonImport 文件解析/Schema9Catalog 候选编辑器及全前端 JSON 调用点；后端原已无损（Python json），补回归锁定。保留 number 字段对超大整数的 fail-loud 提示（改用文本），不静默丢精度。

## HMS-WORK-002 前端自动检测/启动/切换正式与临时环境（已完成）
目标：前端自动检测当前正式/临时环境（只读），通过固定本地启动入口启动并切换；只允许固定预设入口，不提供任意命令执行能力，不绕过正式库保护与临时环境隔离。要求：复用现有 launcher/配置，真实浏览器验证两种环境检测与切换；补充针对性测试。验收：定向+e2e 通过、构建通过；提交推送；交接精简。
完成：新增 `backend/app/services/environment.py` 预定义白名单（formal→8000/start.bat，temp→18082/start_temp.bat，端口可经 HMS_FORMAL_PORT/HMS_TEMP_PORT 覆盖供 e2e 用独立端口）；`main.py` 接入 `GET /api/environment/entries`（只读检测 current+元数据）与 `POST /api/environment/launch`（Pydantic Literal+extra=forbid，非法 key/额外字段 422 拒绝，不触达 subprocess；子进程清洗继承的 HMS_DATA_DIR/HMS_ENVIRONMENT，防从 temp 启动 formal 时泄漏临时目录绕过正式库只读；目标已运行则直接返回 URL 不重复启动）。前端设置页展示当前环境徽标与可切换入口，点击后 no-cors 探测目标存活再导航，无任意命令/参数/路径输入。测试 `test_environment_entries.py` 17 项 + `test_environment_switch_e2e.py` 真实浏览器 4 项（18094/18095 双临时 HMS_DATA_DIR，避开 18082）全通过，`npm run build` 通过。

## HMS-WORK-003 资料库与审核工作台实际流程完善（已完成）
目标：用代表性数据在真实浏览器中走通资料库分类浏览、筛选、审核工作台编辑/审核/修订历史流程，修复影响实际使用的阻塞问题与明显体验缺陷；不改变已定数据模型。验收：真实浏览器验证记录、定向/e2e 测试通过、构建通过；提交推送；交接精简。
完成（第一步）：修复代码审查遗留两项。① frontend/src/losslessJson.ts 重写为自研递归下降解析器+自定义序列化器，消除标记字符串注入/正则替换导致的小数科学计数法溢出、超大整数、特殊字段名（引号/反斜杠/Unicode/类标记键）、字符串值含类标记文本的静默损坏；溢出浮点与畸形数字 fail-loud。② backend/app/services/environment.py + main.py 切换前以 TCP+version+mode 验证目标服务身份与环境，端口被错误环境或非本项目服务占用时抛 EnvironmentConflict→HTTP 409，不误判已运行、不误导航。补 tests/test_lossless_json.mjs（9 类边界）与 test_environment_entries.py（6 项真实套接字探测+路由 409），24+4 项通过，前端构建通过；隔离端口，不碰 18082/正式库，不动 docs 历史归档。
完成（前置）：cherry-pick dev/parallel-001-integration 的 44a0cfd 到本分支（cd942ad）：恢复阶段十六环境状态合同文本（另一环境地址+start_X.bat 提示、“本页不提供启动环境、迁移或写入控件。”），环境入口 label 改渲染“{label}入口”消除与 header badge 的 get_by_text 歧义；重建 dist（index-CRo4EQy6.js），本地 npm run build 复现同哈希；test_schema9_catalog_ui + test_environment_entries + test_environment_switch_e2e 共 51 项通过。
完成（主体）：新增 tests/test_work003_catalog_flow_e2e.py（真实浏览器 Chromium，隔离端口 18096 + 独立临时 HMS_DATA_DIR，由 pilot-001-100 迁移出 227 条代表性数据，不碰 18082/正式库/共享 HMS-Temp-Data），走通并断言：① 分类切换过滤（人物/职业/技能/装备，列表仅显示对应类型）；② 搜索过滤与清除（服务端 q 检索）；③ 显示归档勾选/取消（已归档词条显隐）；④ UI 归档与取消归档（版本递增、状态文案）；⑤ 编辑保存→版本 v2；⑥ 历史版本快照查看；⑦ 回滚 v1 差异预览与确认→版本 v3 内容还原。审核工作台编辑/审核/修订历史由 tests/test_schema9_catalog_e2e.py 覆盖（连续审核、多修订累积、字段类型保留、renameKey 冲突、观察证据下钻、正式禁写、旧版导入不降级）并通过。发现并修复阻塞：App.tsx open() 无陈旧请求保护，在途 open 迟到 setEntry 会在用户返回列表/切换分类后把详情重挂载回列表之上（列表闪现后被覆盖、搜索框等控件无法交互）；以 openReq 世代计数（useRef）保护 open，仅最新请求允许 setEntry，nav/返回列表前递增使在途请求失效——纯前端鲁棒性修复，不改数据模型/接口。重建 dist（index-BPlCEgFy.js）。验证：新 e2e 4 项连续两轮通过；test_schema9_catalog_e2e(9) + test_schema9_catalog_ui + test_environment_entries + test_environment_switch_e2e 共 60 项回归通过；npm run build 通过。截图存本地运行目录（~/orca/runtime/hms-trae-work003/e2e-screenshots），未入库。

## HMS-WORK-004 核对阶段三剩余功能并形成阶段成果（已完成）
目标：对照 `docs/review/HMS-PARALLEL-003/` 合同核对阶段三剩余功能落地情况，列出已实现/缺失/偏差并补齐缺口（不做企业级认证扩展）。产出：精简核对清单（可供 ChatGPT 审阅）。验收：缺口修复或明确记录；定向测试通过；提交推送；交接精简。
完成：源码逐项对照模块1/2/3 合同 + 定向测试复跑，结论为合同功能均已落地（模块1 facets/global observations/identity_status 过滤与前端分类下钻；模块2 canon import formal 403 守卫与前端导入提示；模块3 health mode/port、launcher 固定端口 fail-fast、前端设置页只读展示）。补齐 1 项已批准范围内前端缺口：模块1 §2.4 分类点击应滚动实体列表到视口，原实现缺 scrollIntoView——新增 entityListRef 并在 pickCategory 对 type/continuity/identity 调用 scrollIntoView，补定向测试 test_category_chip_scrolls_entity_list_into_view（_open 增可选 init_script 注入拦截断言），重建 dist（index-yI1m_zAb.js）。产出 `docs/review/HMS-WORK-004/核对清单.md`，记录 1 项非阻塞测试覆盖缺口（模块2 §5.1 第3条前端 UI mock 断言，实现已落地、formal 写入在 HTTP 层已锁定，建议后续补）与 2 项待后续阶段/owner 批准的待决项（staging→formal 晋升流、正式库 Schema9 升级）。验证：后端定向 43 项 + catalog_ui 24 项（含新增）+ work003 真实浏览器 e2e 4 项全通过，npm build 通过；正式库 mtime 2026-12-26 未触碰；隔离端口 18101–18105。

## HMS-WORK-005 人物成长模拟与可视化二设编辑器（待开始）
前置：按已批准详细设计进入开发；设计未定部分先提交 ChatGPT 决策，不自行定架构。验收：按设计交付最小可用功能与测试、真实浏览器验证；提交推送；交接精简；设计决策清单交 DSH→ChatGPT。

## HMS-FILESYSTEM-002 迁移与环境切换收尾（已完成）
完成 Source/Codex/TRAE 工作区规范化、路径配置迁移、Git common-dir 解耦、数据库生命周期分层和定向验证。正式库未写入。待处理事项包括 Orca 重新关联 Source、确认旧回滚目录停用时间，以及补齐可用 Playwright 浏览器后重跑真实浏览器切换验收。

## HMS-FILESYSTEM-003 CodeBuddy 工作区初始化及迁移最终收尾（已完成）
完成：基于 Source 最新本地基线建立 `Development-CodeBuddy` 独立仓库与 `dev/codebuddy-development`；复用已有缓存配置独立 Python/Node 环境与 `Runtime\DevData\CodeBuddy`。环境切换增加 `data_dir` 身份核对、冷启动就绪确认，跨源仅放行只读 `/api/health`，修正正式环境 e2e 构造与过时数据库目录文案，重建构建产物；恢复真实 Chromium 浏览器测试（37 项定向测试通过）。增量修复审阅包脚本排除 `.git` 等无关文件并附提交清单、差异、测试结果与校验清单。正式库未写入；未执行范围外业务开发。
集成修复（ChatGPT 审查必改）：`config.workspace_dev_data_dir()` 统一工作区路径解析，启动脚本经 `launcher.py --dev-data-dir` 动态获取隔离目录，清除公共 BAT 中的 `CodeBuddy` 硬编码；`preview.bat` 改为调用 `start_temp.bat`，环境标识与数据库模式一致（temp/custom）。补充工作区隔离回归测试与真实 BAT 冷启动验证；正式库未启动未修改。

## JSON 精度缺陷（全书批量入库前必修，待设计）
已记录外部复现的 `9007199254740993.0`、`9.007199254740993e15`、`1e-400` 和 `__proto__` 字段问题。本轮不重写解析器，不启动 WORK-005，不进行全书导入。

## HMS-NIGHT-004 任务 A 前端视觉样式统一（已完成，2027-01-01）
完成能力导入、副职业、原著资料导入三页面表单与文件选择控件样式统一，复用 `.form`/`.upload` 体系并补充公共表单样式；A4 有限修复职业路线与原著审计历史文件控件；重建 dist 并通过真实 Chromium 交互/样式验证，既有 UI 脚本功能断言通过。

## HMS-NIGHT-004 任务 B 资料库与审核工作台可用性完善（已完成，2027-01-01）
修复临时审核资产精确查询、v2 搜索通配符转义、无修订资产审核、审核资产加载错误提示、观察证据来源详情清理与错误显示、legacy_unresolved 身份标签与筛选、资料库新增资料与保存导航竞态；重建 dist，Schema9 v2 HTTP 21 项、Mock Chromium UI 26 项、真实 Chromium e2e 13 项通过。

## HMS-NIGHT-004 任务 C 现有人物成长功能完善（已完成，2027-01-01）
修复按章节状态职业移除过滤与事件顺序校验、能力类别筛选、成长能力获取事件证据显示、章节成长时间线刷新与中文类型/错误状态；重建 dist，后端定向 12 项与真实 Chromium 人物流程验证通过。

## HMS-NIGHT-004 任务 D 职业体系与可视化编辑器完善（已完成，2027-01-01，核查无改动）
授权范围全项核查未发现需修复的明确功能缺陷；后端定向 11 项与真实 Chromium 联动/交互探针 PASS；任务 C 提交补推成功；记录非缺陷改进项（面板职业路径 stage_key 显示可读性）留待 ChatGPT 评估。

## HMS-NIGHT-004 任务 E 技能专长装备及副职业完善（已完成，2027-01-01）
修复能力批量导入 payload 混入文件名致 422、编辑已有定义必 409（列表缺 revision_token）、换文件旧预览残留三项实证缺陷；重建 dist；后端定向 9 项与真实 Chromium 探针及既有 UI 套件 PASS。

## HMS-NIGHT-004 任务 F 核心链路联调与最终集成（已完成，2027-01-01）
修复同页配置版本推进后路线保存 409 且无草稿的缺陷（版本冲突取最新 revision 重试一次）；核心创作链路端到端真实 Chromium PASS；Source 快进集成至 9845d7c 并推送，全量回归 484 项 OK，正式库未变；生成唯一精简审阅包。

## HMS-TOOLCHAIN-001-R1 工程工具修复、统一集成与共享（已完成，2027-01-01）
目标：修复外部审查指出的两项遗留缺陷（git-sync 推送安全检查与实际推送分支错位；bundle 显式 include 子目录路径处理缺陷可能泄漏敏感内容），AGENTS.md 精简至 2~4KB，工具详情移入 README 按需读取，并将修复选择性集成回 Source 基线（dev/parallel-001-integration）。完成：① `tools/git-sync.ps1` 仅推送当前分支、`-Branch` 不一致 fail-closed（exit 5），安全检查针对实际待推送分支/提交对象，无上游新分支用与 origin 默认分支 merge-base 为基线，无法判定时拒绝；保留既有兼容修复（BOM/Invoke-Git/无上游容错/status exit 0）。② `tools/package_codex_review_bundle.py` 每个 --include resolve 到真实路径后校验仍在允许根内（捕获 symlink 逃逸）、不含敏感目录段、后缀允许集，不满足非零退出+明确原因不静默跳过；子目录路径在 manifest/zip 中保留。③ 补最小定向测试（test_git_sync_push 5 项、test_package_codex_review_bundle 新增 4 项）。④ AGENTS.md 精简至 2769 字节，参数/依赖/限制移入 scripts/README.md 与 tools/README.md。⑤ 在 Source 检出 cherry-pick 3 个工具/文档提交，定向测试通过后普通推送 origin/dev/parallel-001-integration（fast-forward 6d32fd9..0c8eff6，未合并 main/未 force push）。⑥ 生成审阅包 HMS-TOOLCHAIN-001-R1-review-bundle-20270101.zip（790159 字节，SHA256 504f4133…，0 敏感泄漏）。验证：Development-TRAE 与 Source 定向各 11 项（10 通过 +1 跳过 symlink 权限）均 exit 0；正式库未触碰。专项分支 `dev/toolchain-001-r1`。
