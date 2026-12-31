# TASK_QUEUE（按优先级；每任务 300～600 字）

## HMS-WORK-001 候选编辑：嵌套 JSON 与超大数值精度保护（已完成）
问题：候选字段编辑/导入中，嵌套 JSON 字符串易被二次转义或误解析；超出 JS safe integer 的大整数（长 ID、编号等）经 JSON.parse/序列化会丢精度。要求：定位相关前端/后端读写路径并修复，保持原始文本与数值精度不丢失，不改变已锁定数据模型/正式库；补充针对性回归测试（含嵌套 JSON、大整数边界、保存-重读一致性）。验收：相关定向测试通过、前端构建通过；提交并推送 `dev/trae-review-workbench`；交接只写提交/改动/测试/阻塞/下一任务。
完成：新增 `frontend/src/losslessJson.ts`（parseLossless/stringifyLossless，超 2^53-1 整数→BigInt 往返、嵌套结构/字符串原样保留、非法 JSON 抛错），接入 App.api()/CanonImport 文件解析/Schema9Catalog 候选编辑器及全前端 JSON 调用点；后端原已无损（Python json），补回归锁定。保留 number 字段对超大整数的 fail-loud 提示（改用文本），不静默丢精度。

## HMS-WORK-002 前端自动检测/启动/切换正式与临时环境（已完成）
目标：前端自动检测当前正式/临时环境（只读），通过固定本地启动入口启动并切换；只允许固定预设入口，不提供任意命令执行能力，不绕过正式库保护与临时环境隔离。要求：复用现有 launcher/配置，真实浏览器验证两种环境检测与切换；补充针对性测试。验收：定向+e2e 通过、构建通过；提交推送；交接精简。
完成：新增 `backend/app/services/environment.py` 预定义白名单（formal→8000/start.bat，temp→18082/start_temp.bat，端口可经 HMS_FORMAL_PORT/HMS_TEMP_PORT 覆盖供 e2e 用独立端口）；`main.py` 接入 `GET /api/environment/entries`（只读检测 current+元数据）与 `POST /api/environment/launch`（Pydantic Literal+extra=forbid，非法 key/额外字段 422 拒绝，不触达 subprocess；子进程清洗继承的 HMS_DATA_DIR/HMS_ENVIRONMENT，防从 temp 启动 formal 时泄漏临时目录绕过正式库只读；目标已运行则直接返回 URL 不重复启动）。前端设置页展示当前环境徽标与可切换入口，点击后 no-cors 探测目标存活再导航，无任意命令/参数/路径输入。测试 `test_environment_entries.py` 17 项 + `test_environment_switch_e2e.py` 真实浏览器 4 项（18094/18095 双临时 HMS_DATA_DIR，避开 18082）全通过，`npm run build` 通过。

## HMS-WORK-003 资料库与审核工作台实际流程完善（进行中：第一步完成，主体待开始）
目标：用代表性数据在真实浏览器中走通资料库分类浏览、筛选、审核工作台编辑/审核/修订历史流程，修复影响实际使用的阻塞问题与明显体验缺陷；不改变已定数据模型。验收：真实浏览器验证记录、定向/e2e 测试通过、构建通过；提交推送；交接精简。
完成（第一步）：修复代码审查遗留两项。① frontend/src/losslessJson.ts 重写为自研递归下降解析器+自定义序列化器，消除标记字符串注入/正则替换导致的小数科学计数法溢出、超大整数、特殊字段名（引号/反斜杠/Unicode/类标记键）、字符串值含类标记文本的静默损坏；溢出浮点与畸形数字 fail-loud。② backend/app/services/environment.py + main.py 切换前以 TCP+version+mode 验证目标服务身份与环境，端口被错误环境或非本项目服务占用时抛 EnvironmentConflict→HTTP 409，不误判已运行、不误导航。补 tests/test_lossless_json.mjs（9 类边界）与 test_environment_entries.py（6 项真实套接字探测+路由 409），24+4 项通过，前端构建通过；隔离端口，不碰 18082/正式库，不动 docs 历史归档。主体（真实浏览器走通资料库/审核工作台流程）待开始。

## HMS-WORK-004 核对阶段三剩余功能并形成阶段成果（待开始）
目标：对照 `docs/review/HMS-PARALLEL-003/` 合同核对阶段三剩余功能落地情况，列出已实现/缺失/偏差并补齐缺口（不做企业级认证扩展）。产出：精简核对清单（可供 ChatGPT 审阅）。验收：缺口修复或明确记录；定向测试通过；提交推送；交接精简。

## HMS-WORK-005 人物成长模拟与可视化二设编辑器（待开始）
前置：按已批准详细设计进入开发；设计未定部分先提交 ChatGPT 决策，不自行定架构。验收：按设计交付最小可用功能与测试、真实浏览器验证；提交推送；交接精简；设计决策清单交 DSH→ChatGPT。
