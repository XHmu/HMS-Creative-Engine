# HMS Creative Engine 开发工具链

- 涉及 GitHub 远端查询、分支信息和 PR 审查时，优先使用已配置的 GitHub MCP。
- 本地 Git 提交和标准推送继续使用 Git，不使用 MCP 文件上传替代 Git 历史同步。
- 涉及前端功能验证时，优先使用 Playwright MCP 或项目已有的浏览器自动化能力。
- 涉及 React、TypeScript、Vite、FastAPI、Python、Playwright 等第三方库接口时，优先使用 Context7 查询对应版本文档。
- MCP 不可用时使用安全替代方法，并在交接记录中说明限制。
- MCP 不得绕过正式数据库保护、临时环境隔离或 Git 安全规则。
- 单个 MCP 不可用时继续推进其他不受影响的开发工作。

## 低消耗开发工作流（HMS-WORKFLOW-002）
- 每轮开工只读：本文件、`WORK_STATE.md`、`TASK_QUEUE.md`、`DECISIONS.md`、对应任务与必要源码；不读完整群聊历史、历史审阅包、全书数据包和无关源码。
- 只做当前任务队列中的任务；完成后更新 `WORK_STATE.md`（≤1000 字）与对应任务条目。
- 长输出/完整 diff/测试日志写本地文件，不整段贴入对话；定向测试优先，模块回归次之，全量测试仅集成/高风险时做；禁止删减或跳过失败测试。
- 不重复生成高度重复的进度报告、合同、检查清单、审阅包；交接只写：提交、修改成果、测试结果、阻塞、下一任务。
- 常规任务上下文目标 3～5 万 tokens；接近预算时保存进度并结束会话；每轮保留明确 Git 提交并普通推送开发分支。
- 安全红线：正式库 `D:\Documents\HMS-Creative-Engine\data\hms.db` 只读，未经 owner 书面批准不得迁移/正式入库/改数据架构；不启用真实认证/外部查询/在线升级/自动推进。

## 工程工具索引（HMS-TOOLCHAIN-001）

本工作区 `D:\Documents\HMS-Creative-Engine\Development-TRAE` 的可复用工程脚本。直接复用，不重写。路径均相对工作区根；`.ps1` 在 PowerShell 5.1 下执行，`.py` 用 `.venv\Scripts\python.exe`。

### scripts/ — 环境检查与测试入口

| 脚本 | 用途 | 调用 | 复用状态 / 限制 |
|---|---|---|---|
| `scripts/check-env.ps1` | 检查 Python/venv/FastAPI/Uvicorn/Pydantic/Playwright/Chromium 缓存/Node/npm/前端依赖/Git | `scripts\check-env.ps1` | 可直接复用，已验证 PASS（exit 0）。Chromium 路径硬编码本机 `%LOCALAPPDATA%\ms-playwright\chromium-1260`。 |
| `scripts/check-network.ps1` | 探测 Windows/环境代理、本地 12450 端口、GitHub、PyPI、npm 连通性 | `scripts\check-network.ps1` | 可直接复用；结果依赖网络环境，非脚本缺陷。 |
| `scripts/setup-dev.ps1` | 建 `.venv`、装 backend/requirements 与 test/browser、`npm ci`、跑 `test_api.py`、`pip check` | `scripts\setup-dev.ps1` | 可复用；需联网，会重装依赖与跑测试，非必要不整跑。已验证语法可解析。 |
| `scripts/restore-dev.ps1` | `.venv` 损坏时备份重建并重装依赖；健康则直接退出 | `scripts\restore-dev.ps1` | 可复用；需联网。已验证语法可解析。 |
| `scripts/run-tests.ps1` | 隔离临时 `HMS_DATA_DIR` 跑 unittest；可选 `-Pattern` 定向 | `scripts\run-tests.ps1 [-Pattern test_xxx.py]` | 可直接复用，已验证通过且正确传播退出码（exit 0）。 |

### tools/ — 工程与审阅工具

| 脚本 | 用途 | 调用 | 复用状态 / 限制 |
|---|---|---|---|
| `tools/git-sync.ps1` | Git 状态/拉取/安全推送/校验/代理诊断（`status fetch push verify doctor`） | `tools\git-sync.ps1 status` 等 | 已修复：① UTF-8 无 BOM 致 PS5.1 解析失败（加 BOM）；② `function Git` 递归遮蔽 `git.exe`（改名 `Invoke-Git` 显式调 `git.exe`）；③ 新分支无上游时 `status` 退出码污染（补 `exit 0`）；④ `push` 的上游/禁路径探测在 `$ErrorActionPreference='Stop'` 下因 native stderr 抛错致新分支无法推送（try/catch 容错，禁路径扫描新分支回退 `git ls-files`）。已验证 `status` exit 0、`push` 门禁生效。推送走 `RequireSafePush`（禁 main/未提交/分叉/禁路径）。 |
| `tools/package_codex_review_bundle.py` | 生成可复现审阅包：文件清单 + SHA256 + Git 提交/diff/状态 + 测试摘要 + 交付说明 + 可选 tokens | `python tools\package_codex_review_bundle.py --output <HMS-Temp-Data 下> --base <基线> --test-summary <文件> --notes <文件> --tokens <文件>`；无 `--output` 则打印 manifest JSON | 已从 `Source` 同步完整版（旧版仅 manifest，缺提交/测试/交付）。已验证排除 `.git/.venv/node_modules/data/HMS-Temp-Data/Raw/Assets/Archive/Staging/Runtime/Automation/*.db/*.log/*.zip/凭据`，`docs/review/` 排除；`--output` 仅限 `..\HMS-Temp-Data` 下。可直接复用。 |
| `tools/audit_*.py` | 只读质量审计（ability/equipment 映射、canon CSV、人物成长、成长回放、导入审阅合同、provenance 完整度、schema002 staging） | 各自 `python tools\<name>.py --help` | 只读，可复用；具体参数见各脚本 `--help`。 |
| `tools/run_quality_audits.py` | 批量跑适用只读审计并输出一份 JSON 汇总 | `python tools\run_quality_audits.py --help` | 可复用。 |
| `tools/build_review_queue.py` | 从审计 JSON 生成只读优先审阅队列 | `python tools\build_review_queue.py --help` | 可复用。 |
| `tools/preview_*.py` / `validate_pilot_temp.py` / `import_pilot_temp.py` | PILOT/canon 资产的只读预览、校验与隔离临时库导入 | 各 `--help` | 可复用；均操作临时/隔离目录，不碰正式库。 |
| `tools/migrate_schema9_temp.py` / `migrate_promotion_audits.py` / `promote_staging_to_formal.py` / `prepare_upgrade.py` / `prepare_shared_data.py` | 临时库 schema9 构建、promotion_audits 迁移演练（TEMP-ONLY）、staging→formal 晋升预演（READ-ONLY）、升级/共享数据准备 | 各 `--help` | 可复用；`promote_*` 为只读预演，正式写入须 owner 书面批准（见 DECISIONS）。 |

### Token / 用量统计入口（D 项）

已有可复用脚本均在 Orca Bot 技能目录，只读扫描本地会话日志，不联网、不推算。

- **Codex + CodeBuddy 汇总**：`C:\Users\XHmu\.orca\bots\hms\skills\token-report\token_report.py`
  - 调用：`python token_report.py [--date YYYY-MM-DD | --since ... --until ...] [--source codex|codebuddy|all] [--codebuddy-dir <路径>] [--json]`
  - 输入：Codex `~/.codex/sessions` + `archived_sessions` 的 JSONL（按 mtime 筛日期，按用户轮次分段，input/cached/output/reasoning/total）；CodeBuddy `~/.codebuddy/projects/<dir>/*.jsonl`（含 `rawUsage.credit` 额度）。
  - 口径：`calls`=模型请求数；tokens 来自各平台 usage 字段；`credit`=CodeBuddy 额度扣减；Codex 额度未在日志中体现→标记未知。输出文本或 `--json`。无缓存。
- **CodeBuddy 单轮/单会话**：`C:\Users\XHmu\.orca\bots\hms\skills\usage-report\usage.ps1 [-Json]`
  - 读 `%USERPROFILE%\.codebuddy\projects\<code>\<CODEBUDDY_SESSION_ID>.jsonl`；`turn*`=最后用户消息后合计（本轮），`session*`=会话累计；credit 为额度。限制：最终回复步骤在输出后才写日志，数字截至回复生成前。
- **hm-dsh / hms-codebuddy**：`C:\Users\XHmu\.orca\bots\hm-dsh\skills\usage-stat\usage.ps1 [-LogPath <文件>] [-Breakdown]`（`hms-codebuddy` 下同名）
  - 读 `.codebuddy\logs\hm-dsh__*.log` 或 `hms-codebuddy` 对应日志；按最后 `conversation_request_id` 聚合当前轮 input/output/total/cached_read 与 credit。
- **TRAE**：未定位到现有可复用统计脚本。会话日志位于 `C:\Users\XHmu\.trae\cli\sessions\<年>\<月>\<日>\rollout-*.jsonl`，但无现成解析器；TRAE 用量数值标记为**未知/未覆盖**，不推算。

### 本任务验证记录

- `check-env.ps1`：全 PASS，exit 0。
- `run-tests.ps1 -Pattern test_start_temp_entry.py`：1 项通过，exit 0。
- `git-sync.ps1 status`：修复后正确显示 repo/branch/改动/HEAD，exit 0。
- `package_codex_review_bundle.py`：manifest 232 文件，敏感路径 0 泄漏，正确捕获 Git 状态。
- `check-network.ps1`：代理与 GitHub HEAD 探测正常；PyPI/npm 视网络环境而定。
- 正式库 `data\hms.db` 未触碰；仅修改 `tools/git-sync.ps1`（编码+递归+退出码）与同步 `tools/package_codex_review_bundle.py`。
