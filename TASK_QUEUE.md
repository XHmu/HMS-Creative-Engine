# TASK_QUEUE（按优先级；每任务 300～600 字）

## HMS-DATA-ENGINE-005-FINAL 限定收尾与 0.8.2-dev 权威版本交付（CodeBuddy，已完成，2027-01-03）
完成：修复候选跨业务类别变更后旧业务投影未同步（安全转换同步实体类型/业务表/上下文/元数据与 v1 快照；不可安全转换与 rejected/duplicate/unsupported 归档并保留明确待处理状态、用户编辑、引用与审核历史；只读候选视图过滤 blocked 并显示真实审核状态；前端候选提示同步真实状态；无 Schema 变更）。新增 `tests/test_data_engine_005_final_cross_category.py` 4 项通过与 R1/temp_business/人物映射/全书隔离集成定向验证通过；外部复现案例 A/B 全书副本前后对照通过。经授权快进合入 Source `dev/parallel-001-integration`（产品源码提交 `265aafc`，VERSION 0.8.2-dev，CHANGELOG/BASELINE 已更新，pending_candidates=[]）；真实 42,606 条临时库备份后经 `start_temp.bat` 增量投影与浏览器验证通过（3,586 实体、204 快照、韩萧 109、资产/修订完整保留）；正式库未变。审阅包 `HMS-Temp-Data\HMS-DATA-ENGINE-005-FINAL-v0.8.2-dev-review-bundle.zip`。停止：等待用户实际使用验收，不自动开启下一轮。

## HMS-DATA-ENGINE-005 任务 B 人物快照/成长事件/获取记录关联（TRAE，已完成，2027-01-02）
完成：在隔离 TRAE 临时库（42,606 staging 资产）将 Schema 9 候选人物快照、成长事件、获取与实例记录映射入现有业务/叙事表（character_snapshots+属性、narrative_events、acquisition_events、narrative_possessions、source_references、import_lineage），全部 candidate/unreviewed/proposed 状态，幂等（重跑 *_written=0），未知属性不补 0，不编造 before/after_json，自由文本保留原文与来源；自修复通过启动 check()（回填 cand_ 定义桩类型表+entity_versions v1、剔除非法 item/blueprint 桩、归一化 attribute 类别）→ 0 违规、fk_violations=0。新增 backend/app/services/candidate_character_mapping.py、tools/map_candidate_characters.py、tests/test_data_engine_005_mapping.py（4 项：幂等+FK 清洁、v2 事件、v2 拥有物、v1 快照/时间线，4/4 OK 13.9s）；frontend/src/CharacterEngine.tsx 最小接通候选成长事件/拥有物展示（未审核徽章+来源资产 ID）并修 SnapshotPanel 标量 .map 崩溃；重建 dist。韩萧闭环样例贯通；真实浏览器 8/8 PASS。正式库 data/hms.db SHA256 a68970c4…2bb2985d 未变；未改 VERSION/CHANGELOG/BASELINE/AGENTS 与 CodeBuddy 共享逻辑。审阅包 HMS-Temp-Data\HMS-DATA-ENGINE-005-TRAE-review-bundle.zip（2.50MB/298 文件/SHA256 c57682e8…e5eb885）。停止：待审查与 CodeBuddy 统一集成候选。

## HMS-VERSION-001 全项目成果一致性核查与统一版本管理（CodeBuddy，已完成实现待审查）

完成：保全外部 ChatGPT 在 `HMS-Creative-Engine-0.6.0` 的 93 个未提交文件与 42,606 条全书临时库（`HMS-Temp-Data\HMS-VERSION-001-backups\chatgpt-0.6.0-20270102`，含 SHA256/MANIFEST）；核查 Source/CodeBuddy/TRAE/Codex/旧 Orca 工作区与历史副本，形成 `HMS-VERSION-001-REPORT.md` 与 `HMS-VERSION-001-RETENTION.md`。在 `dev/codebuddy-version-001` 新增 `VERSION`/`CHANGELOG.md`/`BASELINE.json`、源码标识 health、前端统一版本显示、`tools/baseline_check.py` + `scripts/check-env.ps1 -ExpectedBaseline`、AGENTS/README 规则与定向测试（`test_version_baseline` 8 项等全部通过）；重建 dist。未改业务/Schema/正式库，未升级版本/未建 Tag、未删除历史副本、未合并 Source。待外部 ChatGPT 审查与 owner 集成/清理授权。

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

## HMS-WORK-007 资料审核工作台完善（CodeBuddy 专项，已完成）
完成：新增独立 `frontend/src/StagingReviewWorkbench.tsx`（配套 `stagingReviewModel.ts`/`stagingReview.css`），并在 `App.tsx` 增加「资料审核」独立入口；覆盖结构化详情（业务字段/关联人物职业技能装备/章节/状态，内部 ID 与原始 JSON 默认折叠，未知不转 0）、原始与候选逐字段差异及历史修订查看、未保存修改提示、真实来源证据按需展开且未解析引用不计为证据、审核状态选择/原因必填/候选编辑/保存前确认/结果反馈、409 保留未保存修改且需再次确认不覆盖他人修订；正式环境只读。未改 `Schema9Catalog.tsx`、后端接口/状态枚举、环境切换及正式库。
验证：`test_work007_review_workbench_ui` 6 项 + `test_work007_review_workbench_e2e` 2 项（真实 FastAPI+Chromium+隔离临时库，原始 payload 不变、真实 409、正式 403）共 8 项通过；`npm run build` 通过。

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

## HMS-INTEGRATION-002 并行成果限定集成与可用性修复（CodeBuddy，已完成）
完成：基于 `a6cb302` 在 `dev/hms-integration-002` 接入 WORK-007（`334973e`）与 WORK-006（`cd68b76`）；修复 B1 分类字段兼容与文明/蓝图标签、B2 后端/前端名称解析一致（候选优先、规范名称优先、normalized_name_candidate/raw_name）、C2 目录只读详情+进入审核同 asset_id、C3 审核工作台业务分类/章节筛选、D payload 展开编辑保持嵌套结构/类型精度/未知值、E 冷启动四态保留原文件不自动替换迁移并复用 start.bat 依赖检查。验证：prepare 11、work006 8、work007 UI 10、work007 e2e 2 通过；隔离全书真实验证 PASS（42606/2239/9119/69、payload 保存重启 v2 历史保留原始未变、正式库未变）；统一前端构建通过。未改正式库/设计资源/Schema/正式入库流程；外部 ChatGPT 审查与用户验收未进行。

## HMS-INTEGRATION-001 ���ݹ��̳ɹ�ͳһ����׼��������ɣ�2027-01-01��
�� Source `f76c756` Ϊ���߽��� `dev/hms-integration-001`������ Codex ���ݹ��̳ɹ������ Pilot ����ռ�ûع��޸����޸����ָ����滻Ŀ�꣬���ļ������ָ���ʧ��ʱ������Ҫ���ϲ�����·���������������ϻع���ԡ���ǰ HEAD `93f57ac20ef3981a467251c12faa33b32953cae3` �����͡����� Pilot/Data-Engine �ع� 7 ��ͨ������������ FastAPI��Playwright��ǰ�� node_modules �Ĳ����ڱ�����ȱ��������δα��ͨ����WORK-005����ʽ��Ǩ�ƺ���ǰ�˹��ܲ��ڱ�����Χ��
