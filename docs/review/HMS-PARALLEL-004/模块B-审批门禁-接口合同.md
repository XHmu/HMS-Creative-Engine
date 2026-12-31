# 模块 B — 正式晋升审批门禁：接口合同（含离线命令合同）+ 只读 UI

- 责任 Bot：HMS开发助理-DSH · 工作智能体：应用工程师 TRAE
- 任务编号：HMS-PARALLEL-004（阶段四）· 模块 B：审批门禁
- 分支：`dev/trae-review-workbench`
- 基线 HEAD：`b0ec58b61e0c7ad748138723cb73985c9eebb66d`
- 关联不可变合同与来源：
  - 模块 A 合同 `docs/review/HMS-PARALLEL-004/模块A-晋升预演-接口合同.md`（只读预演端点、资格规则、阻塞分类、CAS 冲突）—— 本模块 UI 的数据源。
  - `HMS-Temp-Data/schema002-review/HMS-SCHEMA-002/staging_schema.sql`（锁定 staging 结构与 CHECK）。
  - `backend/app/services/storage.py`（`SCHEMA9_VERSION`、`SCHEMA9_COMMON_TABLES`、`version()`、`make_backup`、`stage_replace`、`structural_check`）—— 离线命令的备份 / 完整性校验能力来源。
  - `backend/app/main.py`（`check()` 全库校验、`runtime_environment`、`schema9_status`、v2 错误包络）。
  - `docs/architecture/schema8-schema9-gap-analysis.md`、`docs/review/HMS-PARALLEL-003/模块3-正式临时环境-接口合同.md`（formal/temp 隔离、不自动迁移正式库、固定端口）。
  - `docs/review/HMS-PARALLEL-002-R1/P1-后端v2接口合同与变更说明.md`（CAS 409 保留编辑原则，R1）。

---

## 1. 范围与红线

本模块**只做合同 + 浏览器端只读 UI**，**不实现任何正式写入执行路径**。

严格边界（不可逾越）：
- **不实现 temp→formal 实际写入**：不新增任何会写 formal 库的服务器端点、不实现晋升写入代码、不实现自动晋升。
- **不实现在线 Schema 9 升级**：正式库 Schema 9 升级继续保持人工批准与离线工具边界；现有「等待批准」只读提示不改。
- **不新增跨环境请求 / CORS 规则**：一次只连一个后端，不在同一页面跨环境请求（沿用模块 3 既有约束）。
- **不定义审批流用户 / 角色 / 权限模型**：operator 仅为字符串标识（由离线命令调用方传入），不做鉴权系统。
- **不改锁定 Schema / CHECK / 业务规则**：不动 staging_schema.sql / schema.sql。
- **不碰正式库**：UI 只读，不产生对 `D:\Documents\HMS-Creative-Engine\data\hms.db` 的任何写操作。
- UI **不提供**「执行晋升」「写入正式」「在线迁移」等任何触发正式写入的按钮或接口；仅展示待批准项、阻塞原因、预演 diff 与**离线执行指引**（可复制的命令文本）。

## 2. 审批输入合同（定义，本轮不实现）

未来离线命令 / 后续实现阶段使用；本轮仅固化字段语义，不写代码。

```jsonc
{
  "operator": "dsh",                          // 操作者标识（字符串，非鉴权）
  "reason": "第 X 批复核通过：来源已核验、字段映射已确认",  // 审批理由，非空
  "selection": {"mode": "asset_ids", "value": ["asset-a1","asset-a2"]},  // 或 {"mode":"unit","value":"batch-alpha"}
  "candidate_revision_snapshot": {"asset-a1": 3, "asset-a2": 2},  // 审批时各资产的 revision 快照（防审批期间变更）
  "expected_revisions": {"asset-a1": 3, "asset-a2": 2},            // CAS：与快照一致才执行
  "source_evidence_confirmed": true,        // 操作者已确认来源证据可解析（对应模块 A source_evidence 无阻塞）
  "target_schema_version": 9,               // 目标必须为 Schema 9
  "target_environment": "formal",           // 目标环境
  "formal_db_identity": "<db_identity>",    // 来自 /api/v2/schema 的 db_identity，防止误连错库
  "dry_run": true                           // 是否仅预演不写入
}
```

字段约束（合同级，实现时校验）：
- `operator` / `reason` 非空（去空白后）。
- `selection.mode` ∈ `{asset_ids, unit}`；`asset_ids` 最多 200。
- `candidate_revision_snapshot` 必须覆盖 selection 中全部资产；执行前与 `expected_revisions` 一致，且与库内当前 max(revision) 一致，否则拒绝（CAS，409 语义）。
- `source_evidence_confirmed=true` 是执行前提（对应模块 A 无 source_evidence 阻塞）。
- `target_schema_version` 必须等于 9 且目标库 `formal_target_ready`（schema9_status），否则拒绝（schema_incompatible）。
- 资格前置：selection 中全部资产必须 `eligible=true`（模块 A 规则），否则拒绝（review_status 阻塞）。

## 3. 审批结果枚举与审计字段（定义，本轮不实现）

**结果 `decision` 枚举**（锁定）：
- `approved` — 批准，可进入离线执行（dry_run=false 时才真正写入）。
- `rejected` — 拒绝，不执行。
- `needs_more_evidence` — 待补证据，不执行（来源证据不足或 target 未解析）。
- `blocked` — 存在阻塞项（schema_incompatible / review_status / conflict 等），不执行。

**审计记录字段**（合同级；写入位置与表结构待后续实现阶段定义，本轮不落库）：
```jsonc
{
  "audit_id": "<uuid>",
  "decided_at": "<iso utc>",
  "operator": "dsh",
  "decision": "approved",
  "reason": "...",
  "selection": {...},
  "candidate_revision_snapshot": {...},
  "formal_schema_version_at_decision": 9,
  "formal_db_identity": "...",
  "dry_run": true,
  "blockers_at_decision": [...],          // 决策时模块 A 预演的阻塞快照
  "eligible_count": 2,
  "blocked_count": 0
}
```
审计记录**本轮不创建表、不写入**；仅定义字段供后续实现。是否在 formal 库内建 `promotion_audits` 表属未决问题（P-B-3）。

## 4. 离线命令合同（定义，本轮不实现执行代码）

**命令名**：`python -B -m tools.promote_staging_to_formal`（建议路径；具体实现文件后续阶段创建，本轮不创建）。

**参数**：
| 参数 | 必填 | 说明 |
|---|---|---|
| `--staging-db <path>` | 是 | staging 所在 temp 库路径（只读来源） |
| `--formal-db <path>` | 是 | 目标 formal 库路径 |
| `--selection asset_ids=a1,a2` 或 `--selection unit=batch-alpha` | 是 | 晋升选择集 |
| `--operator <str>` | 是 | 操作者标识 |
| `--reason <str>` | 是 | 审批理由（非空） |
| `--expected-revisions <json>` | 否 | CAS 快照；缺省取库内当前 revision |
| `--dry-run` | 否 | 仅输出预演报告，不写 formal（默认建议先跑） |
| `--backup-label <str>` | 否 | 晋升前备份标签，默认 `pre-promotion` |
| `--require-schema9` | 否 | 断言目标库为 Schema 9 且 formal_target_ready（默认开启） |
| `--yes` | 否 | 非交互确认（缺省会二次确认） |

**执行语义（合同级）**：
1. **只读预检**：调用与模块 A 等价的预演逻辑（纯读 staging + formal），确认全部 `eligible`、无阻塞、CAS 匹配、`dry_run` 时输出报告并退出 0。
2. **备份**：`--dry-run` 为 false 时，先 `storage.make_backup(formal_db, backups_dir, label)` 生成晋升前备份（失败则中止，不写 formal）。
3. **事务**：对 formal 库的所有写入在**单个 SQLite 事务**内完成（`BEGIN IMMEDIATE`）；任一步失败 → `ROLLBACK`，formal 库回到备份前状态。
4. **完整性校验**：写入后 `PRAGMA integrity_check` + `storage.structural_check` + `main.check()` 全量校验；失败 → `ROLLBACK` 并报错，保留备份。
5. **失败恢复**：事务失败回滚 + 备份保留 + 非零退出码 + 错误信息；formal 库 mtime/size 应与备份前一致（回滚后）。
6. **幂等**：以 `(asset_id, revision)` 为幂等键；重复执行同一 revision 不重复写入（后续实现定义具体去重逻辑，本轮不实现）。
7. **审计**：写入审计记录（字段见 §3）；审计写入也在同一事务内（失败一同回滚）。
8. **不自动迁移**：若 formal 库非 Schema 9，命令拒绝并提示需先人工执行 Schema 9 离线升级；不触发在线迁移。

**本轮状态**：以上命令**不创建、不实现**；仅在合同与 UI 离线指引中呈现。UI 展示的命令文本为建议形态，标注「未实现，待批准后开发」。

## 5. 浏览器端只读 UI（本轮实现）

UI 复用模块 A 的 `GET /api/v2/staging/promotion-preview` 作为数据源，新增只读「审批门禁」展示层（与模块 A 预演共享 `PromotionGate.tsx` 组件，以视图模式区分）。

**展示内容**：
- 待批准项：`eligible=true` 的候选列表（asset_id、unit、kind、local_id、revision、reason）。
- 阻塞原因：按 category 分组的阻塞项（review_status / missing / source_evidence / schema_incompatible / conflict / target_entity）。
- 预演 diff：模块 A 返回的 `diff`（可用时展示，不可用时展示原因）。
- 原始 payload 只读摘要（sha256 + 顶层键），可展开查看只读原文。
- **离线执行指引**：展示 §4 的建议命令文本（可复制），明确标注「本轮未实现执行；请在离线工具批准后运行」。
- 环境与 Schema 状态（来自 `/api/v2/schema` 与 `/api/schema9/status`）：formal 目标未就绪时醒目提示。

**不展示 / 不提供**：
- 无「执行晋升」「写入正式」「批准并写入」「在线迁移」按钮。
- 无调用写入端点的交互。
- 无跨环境请求（只连当前后端）。

**冲突处理**：预演返回 409 时，展示过期资产列表与「重新读取」按钮，不丢弃用户在页面上的未提交状态（R1 409 保留编辑原则）。

**Schema 9 升级提示**：沿用系统设置页既有「正式库为旧版本，Schema 9 升级需等待批准，当前不会自动迁移」只读提示，本模块不改、不新增迁移入口。

## 6. 权限边界与安全约束

- **只读**：模块 B 前端只发 GET（`/api/v2/staging/promotion-preview`、`/api/v2/schema`、`/api/schema9/status`），不发 POST/PUT/PATCH/DELETE 到任何晋升相关路径。
- **正式库保护**：UI 不连、不写正式库；e2e 断言正式库 mtime/size 全程不变（模块 C）。
- **不新增端点**：本轮不为审批写入新增任何服务器路由（写入端点合同见 §2，但不实现）。
- **不改既有提示**：系统设置页的 Schema 9 等待批准提示保持不变。
- **工作区干净**：截图写运行目录，不污染 docs。

## 7. 未决问题（交 DSH→ChatGPT）

- **P-B-1**：审批结果是否需要持久化到 formal 库的 `promotion_audits` 表？表结构、字段、与 staging 的关联键未规范。本轮不建表。
- **P-B-2**：`needs_more_evidence` 与 `blocked` 的精确边界（来源证据缺失 vs target 未解析 vs schema 不兼容）是否需要更细粒度决策码？当前枚举为粗粒度。
- **P-B-3**：operator 身份是否需要与系统用户/角色绑定？本轮 operator 仅为自由字符串，不做鉴权（任务明确不做用户角色模型）。
- **P-B-4**：离线命令的幂等去重键与「重复执行同一 revision」的判定逻辑无规范（模块 A 仅保证预演幂等，写入幂等待定义）。
- **P-B-5**：审批门禁是否需要「批量批准 / 批量拒绝」的服务端状态机，还是纯离线命令一次性执行？本轮按后者（离线单次执行）设计。

## 8. 验收测试清单

### 8.1 UI 只读断言（Mock UI 测试，`tests/test_promotion_gate_ui.py`）

1. 渲染待批准项（eligible）与阻塞项分组；阻塞原因按 category 显示。
2. 展示预演 diff 与原始 payload 只读摘要。
3. **无正式写入控件**：断言页面不存在「执行晋升」「写入正式」「批准并写入」「在线迁移」按钮（验收 #7）。
4. 展示离线执行指引文本（可复制命令），且标注「未实现 / 离线执行」。
5. 预演 409 时展示冲突列表与「重新读取」，不重置页面状态。
6. formal 目标未就绪时展示 schema_incompatible 阻塞提示。

### 8.2 真实端到端（模块 C）

- 真实后端 + 真实浏览器：打开晋升预演/审批门禁页 → 验证只读展示、无写入控件、离线指引可见、409 冲突交互。截图写运行目录。
- 断言正式库 mtime/size 全程不变。

## 9. 实施顺序

1. 写本合同（本文件）。
2. 前端 `PromotionGate.tsx`：模块 A 预演视图 + 模块 B 审批门禁只读视图（共享组件，视图模式切换）；`App.tsx` 增加「晋升预演」tab。
3. Mock UI 测试（§8.1）。
4. 真实 e2e（模块 C）。
5. 全量回归 → 前端构建 → 提交 → 普通推送 → 回填进度报告。
