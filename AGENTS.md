# HMS Creative Engine 开发工具链

## MCP 使用
- GitHub 远端查询/分支/PR 审查优先用已配置的 GitHub MCP；本地 Git 提交与标准推送仍用 Git，不用 MCP 替代历史同步。
- 前端功能验证优先用 Playwright MCP 或项目已有浏览器自动化。
- React/TS/Vite/FastAPI/Python/Playwright 等第三方接口优先用 Context7 查版本文档。
- MCP 不可用时用安全替代并在交接说明限制；单个 MCP 不可用继续推进其他不受影响的工作。
- MCP 不得绕过正式库保护、临时环境隔离或 Git 安全规则。

## 低消耗工作流（HMS-WORKFLOW-002）
- 每轮只读：本文件、`WORK_STATE.md`、`TASK_QUEUE.md`、`DECISIONS.md`、对应任务与必要源码；不读群聊历史、历史审阅包、全书数据包、无关源码。
- 只做队列中当前任务；完成后更新 `WORK_STATE.md`（≤1000 字）与对应任务条目。
- 长输出/完整 diff/测试日志写本地文件，不整段贴对话；定向测试优先，模块回归次之，全量仅集成/高风险时做；禁止删减或跳过失败测试。
- 不重复生成进度报告/合同/检查清单/审阅包；交接只写：提交、修改成果、测试结果、阻塞、下一任务。
- 常规任务上下文目标 3～5 万 tokens；接近预算保存进度并结束会话；每轮保留明确 Git 提交并普通推送开发分支。

## 安全红线（长期规则）
- 正式库 `data\hms.db`、recovery-backups、RAW/原著/Pilot 数据、有效合同、Git 元数据只读，不得改动或删除；禁止 `git clean/reset/prune` 与 force push。
- 未经 owner 书面批准不得迁移/正式入库/改数据架构；不启用真实认证/外部查询/在线升级/自动推进。

## 版本与开发基线（HMS-VERSION-001）
- 产品版本唯一来源为根目录 `VERSION`（`主版本.功能版本.修订版本`，开发中可带 `-dev`）；版本记录见 `CHANGELOG.md`，统一开发基线见 `BASELINE.json`。版本号、Git 分支/提交、任务编号、数据库 Schema 分别管理，不互相替代；不擅自升级版本、建 Tag/Release。
- Source 是唯一权威集成源码位置；每次新任务启动前运行 `scripts\check-env.ps1 -ExpectedBaseline <任务指定提交或分支>`，核对工作区路径、分支/HEAD、未提交文件、权威基线及任务指定基线。新任务原则上基于最新有效集成基线，在各自规范工作区与独立任务分支开发；并行任务可从同一基线启动，执行中保持指定基线，不因他任务完成强制切换。
- 专项成果正常提交推送、等待审查和授权集成；任务分支最新提交不等于全项目最新有效版本。Source 集成后由指定负责者统一更新 `VERSION`、`CHANGELOG.md`、`BASELINE.json`；后续任务通过公共工具与权威记录识别基线，不依赖聊天记忆。
- 发现未提交或独有成果先提交保全，不覆盖、不强清、不变基；运行信息通过 `/api/health` 返回版本、源码标识、环境与数据目录，前端显示统一来源版本，不把含未提交修改的运行产物称为已提交源码快照。

## 工具复用优先（一个能力只维护一份权威实现）
- `scripts/`：环境检查与测试入口（check-env / check-network / setup-dev / restore-dev / run-tests）。详见 `scripts/README.md`。
- `tools/`：工程与审阅工具（git-sync、package_codex_review_bundle、只读审计、PILOT/canon/schema 隔离工具）。参数/依赖/限制见各脚本 `--help` 与 `tools/README.md`。
- `Automation\usage-stat\usage.ps1`（仓库外，协调助理维护）：公共用量统计脚本，含 README，支持 `-NamePattern` 适配各 Bot 日志。
- 详细参数、依赖、使用限制在上述 README/`--help` 按需读取，不在此重复。

## 用量统计
- Codex/CodeBuddy/各 Bot：由 `Automation\usage-stat\usage.ps1`（只读本地日志）覆盖；协调侧消耗由协调助理汇报。
- TRAE：会话日志在 `~/.trae/cli`（只读统计），无积分换算字段，如实注明、不推算。

> 本轮测试结果与临时状态写入 `WORK_STATE.md`，不留存本文件。
