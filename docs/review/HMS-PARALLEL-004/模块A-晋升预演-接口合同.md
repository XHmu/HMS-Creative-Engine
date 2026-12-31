# 模块 A — staging→formal 晋升预演（只读）：接口合同、数据流、权限边界、验收与未决问题

- 责任 Bot：HMS开发助理-DSH · 工作智能体：应用工程师 TRAE
- 任务编号：HMS-PARALLEL-004（阶段四）· 模块 A：晋升预演
- 分支：`dev/trae-review-workbench`
- 基线 HEAD：`b0ec58b61e0c7ad748138723cb73985c9eebb66d`（阶段三交付，已推送）
- 关联不可变合同与来源：
  - `HMS-Temp-Data/schema002-review/HMS-SCHEMA-002/staging_schema.sql`（staging 表与 CHECK 约束，ChatGPT 锁定，不得修改）— 本合同所有 staging 字段、`disposition` 枚举、`reason` 必填 CHECK 均引用此文件。
  - `backend/app/services/storage.py` — `SCHEMA9_COMMON_TABLES` / `SCHEMA9_STAGING_TABLES` / `SCHEMA9_COMMON_TABLE_COUNT` / `version()` / `SCHEMA9_VERSION`；formal 目标表集合由 `TABLES`（28 张 Schema 8 基表）+ `SCHEMA9_COMMON_TABLES`（34 张新增共有表）组成，共 62 张；staging 8 张表仅存于 temp，永不进入 formal。
  - `backend/app/main.py` — `list_staging_assets_v2` / `get_staging_asset_v2` / `patch_staging_asset_v2`（CAS 模式）/ `schema9_status` / `runtime_environment` / `require_schema9` / `/api/v2` 错误包络 `{code,message,details}` / `TABLES` / `TYPES`（kind→专属表映射）/ `apply()` 写入约定。
  - `docs/review/HMS-PARALLEL-002-R1/P1-后端v2接口合同与变更说明.md` — v2 包络合同、`reason` 必填规则（方案 A，已由 ChatGPT 确认）、CAS 409 行为。
  - `docs/review/HMS-PARALLEL-003/模块2-导入预览-接口合同.md` — 只读预览的 formal/temp 边界与合同格式先例。
  - `docs/architecture/schema8-schema9-gap-analysis.md` — formal 目标 62 表、staging 永不进入 formal、不自动迁移正式库。

---

## 1. 范围与红线

本模块只做**只读「晋升预演」**：给定一组 staging 候选（按 `asset_id` / 批次 `unit` / 选择集 `asset_ids`），生成晋升到 formal 的预演报告，**不写 formal、不写 staging、不产生 revision、不生成任何不可逆状态**。

严格边界（不可逾越）：
- **不写 formal**：不 INSERT/UPDATE/DELETE 任何 formal 表；不调用 `apply` / `record` / `bump` / `persist_*`；不改变 `entities` 等表的任何行。
- **不改 staging**：不写 `staging_asset_revisions`（不产生新 revision）、不改 `original_payload_json`、不改 `candidate_json`、不改任何 staging 表。预演是纯 SELECT。
- **不新增表 / 不改 Schema**：不动 `staging_schema.sql`、不动 `schema.sql`、不动 CHECK/主键/外键/索引；「将写入的 formal 表清单」只列既有锁定表名，不新增表。
- **不发明业务规则**：staging→formal 的字段映射规则、目标实体推导规则、晋升写入流程均无既有规范；本模块只列已有信息，不足处记入未决问题（§6），不自行决定映射。
- **不碰正式库**：开发与测试一律独立临时 `HMS_DATA_DIR`；绝不连接 / 修改 `D:\Documents\HMS-Creative-Engine\data\hms.db`。
- **幂等只读**：同一选择集重复预演，staging 无变化、无新 revision、formal 库 mtime/size 不变（验收 #5）。

资格规则（本合同核心，必须写明并实现）：
- **仅 `disposition == "accepted"` 且 `reason` 去空白后非空**的候选进入「可晋升集合」（`eligible=true`）。
- `needs_review` / `unreviewed` / `rejected` / `duplicate` / `unsupported` 及任何其他状态 → 一律列为阻塞项（category=`review_status`）。
- 异常数据：`disposition == "accepted"` 但 `reason` 为空 / 空白（理论上被锁定 CHECK 阻止，若因历史/直插存在）→ 列为阻塞（category=`missing`，code=`accepted_reason_blank`），不进入可晋升集合（验收 #1）。

## 2. 接口合同

### 2.1 端点

`GET /api/v2/staging/promotion-preview`

**选择参数（三选一，恰好一个）**：
| 参数 | 类型 | 说明 |
|---|---|---|
| `asset_id` | string | 单个资产预演；资产不存在 → 404（与 `get_staging_asset_v2` 一致） |
| `unit` | string | 批次预演，映射 `a.unit`（与既有 `list_staging_assets_v2` 的 `batch`/`unit` 一致）；无匹配 → 返回 total=0，非错误 |
| `asset_ids` | string | 逗号分隔的 asset_id 选择集；最多 200 个；部分不存在 → 在响应 `not_found` 列出，其余正常处理（不整体 404） |

**并发 / CAS 参数（可选）**：
| 参数 | 类型 | 说明 |
|---|---|---|
| `expected_revisions` | string（URL 编码的 JSON 对象 `{"asset_id": <revision:int>}`） | 客户端持有每个资产的预期 revision；任一资产当前 max(revision) 与预期不符 → 409，`details.conflicts` 列出过期资产，要求客户端重新读取（验收 #2，对齐 R1 的 409 保留编辑原则：预演本身只读无编辑可丢，但该冲突结果会被模块 B 审批门禁消费，确保审批前视图新鲜） |

**其他**：`page` / `page_size`（仅对 `unit` 大批量分页，默认 1/50，page_size≤200）；`asset_id` / `asset_ids` 不分页。

### 2.2 响应（200，staging 可用时）

```jsonc
{
  "available": true,
  "read_only": true,
  "generated_at": "2026-12-31T...Z",
  "selection": {"mode": "asset_id"|"unit"|"asset_ids", "value": "...", "requested_count": 3},
  "environment": {"mode": "temp"|"formal"},
  "schema": {
    "version": 9,
    "formal_target_ready": true|false,        // 来自 schema9_status().formal_target.ready
    "formal_missing_tables": ["..."],         // 非 Schema 9 / 缺表时列出
    "staging_enabled": true
  },
  "summary": {
    "total": 3,
    "eligible": 1,                            // 通过审核状态门槛：accepted + reason 非空
    "ready": 0,                               // eligible 且无任何阻塞（真正可晋升）
    "blocked": 2,                             // 存在任一阻塞（含未通过门槛者）
    "blocker_counts": {
      "review_status": 1, "missing": 0, "source_evidence": 0,
      "schema_incompatible": 0, "conflict": 0, "target_entity": 1
    }
  },
  "blockers_global": [                         // 预演级阻塞（如 formal 目标未就绪）
    {"category":"schema_incompatible","code":"formal_target_not_ready","message":"正式目录未就绪：缺失 X 张表","severity":"blocking"}
  ],
  "items": [
    {
      "asset_id": "asset-rev",
      "unit": "batch-alpha", "kind": "candidate", "local_id": "lrev",
      "current": {"revision": 3, "disposition": "accepted", "reason": "r3", "expected_revision_matches": true},
      "eligible": true,
      "blockers": [],
      "original_payload_summary": {            // 只读摘要，绝不改动 original_payload
        "sha256": "<64 hex>",
        "top_level_keys": ["name"],
        "byte_length": 17
      },
      "original_payload": {"name":"多修订"},   // 解码后的只读原文（用于前端展示；验收 #6 前后不变）
      "candidate": {"name":"v3"},               // 解码后的只读候选
      "target_entity": {
        "resolved_target_id": null,             // 来自 staging_entity_resolutions 的 confirmed 行；无则 null
        "kind": "candidate",
        "candidate_name": "v3",
        "mapping_defined": false,                // 未决问题 P-A-3：映射规则未规范
        "note": "推导规则不足，仅列出已有信息，不自行映射到 formal 实体"
      },
      "source_evidence": {
        "source_refs": [],                       // 解码 source_refs_json
        "reference_candidates": [],              // 解码 reference_candidates_json
        "resolvable": [],                        // [{source_id, exists:bool}] 逐条核对 source_references
        "missing": []                            // 引用了但 source_references 不存在 / 空
      },
      "formal_tables": {
        "universal": ["entities","entity_aliases","entity_sources","field_provenance","entity_relations"],
        "kind_specific": [],                     // 若 kind ∈ TYPES 映射则为 [TYPES[kind]]，否则空
        "note": "仅列既有锁定表名（schema.sql 中存在），不新增表；实际写入表集由未定义的 staging→formal 映射规则决定（未决问题 P-A-3），本清单为依据既有 apply()/TYPES 约定的推测性投影，非权威"
      },
      "diff": {
        "available": false,                      // 有 resolved_target_id 时才可用
        "reason": "未解析到目标实体，无法生成 formal 对比",
        "changes": []                            // 可用时为 [{field, formal_current, candidate, op}]
      }
    }
  ],
  "not_found": ["asset-zzz"]                     // 仅 asset_ids 模式下，请求但库中不存在的 id
}
```

### 2.3 响应（200，staging 不可用 / 非 Schema 9）

当 `staging_assets` 表不存在（如 formal 环境）或 `version != 9`：
```jsonc
{
  "available": false,
  "read_only": true,
  "message": "当前数据库没有 Schema 9 staging 目录",
  "schema": {"version": 8, "formal_target_ready": false, "formal_missing_tables": [...], "staging_enabled": false},
  "environment": {"mode":"formal"},
  "blockers_global": [{"category":"schema_incompatible","code":"staging_unavailable","message":"...","severity":"blocking"}]
}
```
注意：非 Schema 9 时走 `require_schema9` 的 503 分支（与其他 v2 读一致，包络 `{code:503,...}`）；仅 staging 表缺失但版本为 9 时走上述 200 `available:false`。

### 2.4 冲突响应（409）

`expected_revisions` 提供且任一资产 revision 过期时：
```jsonc
{
  "code": 409,
  "message": "部分暂存资产已更新，请重新读取后再预演",
  "details": {
    "conflicts": [
      {"asset_id":"asset-a1","expected":1,"current":2}
    ]
  }
}
```
前端收到 409 后提示用户重新读取，**不丢弃**用户在预演页/审批门禁上的未提交编辑（R1 原则；预演页本身无编辑，但冲突语义传递给模块 B）。

### 2.5 错误边界

| 场景 | 状态 | 包络 |
|---|---|---|
| 未提供任何选择参数 / 提供多个选择参数 | 400 | `{code:400,message:"需提供且仅提供一种选择方式（asset_id / unit / asset_ids）",details:{}}` |
| `asset_id` 不存在 | 404 | `{code:404,...}` |
| `asset_ids` 超过 200 个 | 400 | `{code:400,...}` |
| `expected_revisions` 非合法 JSON 或值非整型 | 400 | `{code:400,...}` |
| 数据库非 Schema 9 | 503 | `{code:503,...}`（`require_schema9`） |
| 冲突 | 409 | 见 §2.4 |
| 环境模式 | 无限制（temp / formal 均可只读调用；formal 下 staging 表通常不存在 → §2.3） |

### 2.6 只读性保证（实现约束）

- 处理器仅使用 `SELECT` / `PRAGMA`，不出现 `INSERT`/`UPDATE`/`DELETE`/`REPLACE`。
- 不调用 `main.transaction()` 之外的任何写入辅助；为可证明只读，处理器内部对 staging/formal 表只做读查询。
- 重复调用必须返回结构一致（`generated_at` 除外）且不改变 DB（验收 #5 用 mtime/size 与行数断言）。

## 3. 数据流

```
客户端 ──GET /api/v2/staging/promotion-preview?asset_ids=a1,a2&expected_revisions={"a1":2}──▶ 后端
  1. require_schema9(c)                         非 Schema9 → 503
  2. 校验选择参数（三选一）                       非法 → 400
  3. 解析 expected_revisions（若提供）           非法 → 400
  4. SELECT staging_assets + 最新 revision       （纯读）
  5. 逐资产校验 CAS（current vs expected）        任一过期 → 409 + conflicts
  6. 逐资产计算：eligible / blockers / 摘要 / 证据 / formal 表投影 / diff（纯读 SELECT source_references / entities / staging_entity_resolutions）
  7. 汇总 summary / blockers_global（schema9_status 只读）
  8. 返回 200 JSON
  ─────────────────── 全程零写入 ───────────────────
```

## 4. 阻塞项分类（枚举，实现与前端一致）

`category` 取值（锁定，不新增）：
- `review_status` — disposition ≠ accepted（含 needs_review/unreviewed/rejected/duplicate/unsupported）
- `missing` — accepted 但 reason 空白；candidate 为空；target_entity 未解析（归入 target_entity）
- `source_evidence` — source_refs / reference_candidates 引用了不存在的来源，或两者皆空且候选需要证据（验收 #3）
- `schema_incompatible` — formal 目标未就绪 / 非 Schema 9 / 缺必需表（验收 #4）
- `conflict` — revision 过期（CAS 不匹配；通常走 409，也在 item 内标注 expected_revision_matches=false）
- `target_entity` — 无 confirmed 目标实体解析（staging_entity_resolutions 无 confirmed 行）

每个 blocker 含 `category` / `code` / `message` / `severity`（`blocking` 全部为 blocking；本轮无 warning 级晋升阻塞）。

## 5. 权限边界与安全约束

- **环境**：只读端点 temp / formal 均可调用；formal 下无 staging 表 → 返回 `available:false`（§2.3）。不存在 formal 被写入的路径。
- **正式库保护**：处理器不连接 `data\hms.db`；测试用独立临时 `HMS_DATA_DIR`；验收全程断言正式库 mtime/size 不变（模块 C）。
- **不锁定变更**：不动 staging_schema.sql / schema.sql / CHECK / 业务规则 / 实体分类。
- **原始 payload**：只读解码展示 + sha256 摘要；预演前后 `original_payload_json` 逐字节不变（验收 #6）。
- **端口**：真实 e2e 用 18092/18093 等不冲突端口，不占 18082/8000。
- **工作区干净**：截图默认写运行目录 `C:/Users/XHmu/orca/runtime/hms-trae-schema9/`，不污染已提交 docs；重复跑后 `git status` 干净。

## 6. 未决问题（交 DSH→ChatGPT，不自行决定）

- **P-A-1**：staging 候选 `kind` 到 formal 实体类型 / 专属表的权威映射规则无规范。当前 `formal_tables.kind_specific` 仅在 `kind ∈ TYPES` 时投影既有约定，其余留空并标注非权威。需 ChatGPT 定义映射表。
- **P-A-2**：目标实体推导规则（何时新建 entity、何时匹配既有 entity、匹配键是什么）无规范。当前仅读取 `staging_entity_resolutions` 的 confirmed `target_entity_id`，无则标 null。需定义推导/匹配规则。
- **P-A-3**：staging→formal 的字段级映射（candidate 的哪些 key 写入 entities 的哪些列、哪些写入专属表、哪些写入 observations）无规范。`diff` 仅在有已解析目标实体时做字段存在性对比，不做语义映射。需定义字段映射契约。
- **P-A-4**：晋升写入的事务边界、幂等键、revision/version 生成、审计记录归属无规范（留待模块 B 离线命令合同与后续实现阶段）。本轮不实现任何写入。
- **P-A-5**：`source_evidence` 阻塞的判定阈值（是否所有候选都强制要求至少一条可解析来源，还是按 kind 区分）无规范。当前实现：引用了不存在的来源 → 阻塞；两者皆空 → 记为 `missing` 级提示（severity=blocking 但 code 区分），是否应阻塞晋升待确认。

## 7. 验收测试清单

### 7.1 后端真实 HTTP（`tests/test_promotion_preview_api.py`，新增）

1. **资格规则**（验收 #1）：
   - accepted + reason 非空 → `eligible=true`，无 review_status 阻塞。
   - needs_review / unreviewed / rejected / duplicate / unsupported → `eligible=false`，blocker category=`review_status`。
   - 构造一条 accepted 但 reason 为空的异常行（直插绕过 CHECK，仅测试数据）→ `eligible=false`，blocker code=`accepted_reason_blank`。
2. **CAS 冲突**（验收 #2）：提供 `expected_revisions` 与当前不符 → 409 + `details.conflicts`；匹配 → 200 且 `expected_revision_matches=true`。
3. **来源证据缺失**（验收 #3）：`source_refs` 引用不存在的 source_id → blocker category=`source_evidence`；空引用 → 缺失项。
4. **Schema 不兼容**（验收 #4）：mock formal_target 缺表 / 非 Schema 9 → `blockers_global` 含 `schema_incompatible`。
5. **幂等只读**（验收 #5）：连续预演 N 次 → staging_asset_revisions 行数不变、`user_version` 不变、hms.db mtime/size 不变、无新增 revision。
6. **原始 payload 不变**（验收 #6）：预演前后 `original_payload_json` 与 sha256 一致。
7. **只读证明**：预演前后对 staging_assets / entities 行数与 max(revision) 断言不变。
8. 选择参数校验：三选一违规 → 400；`asset_id` 不存在 → 404；`asset_ids` 部分缺失 → `not_found` 列出；`asset_ids`>200 → 400。
9. formal 模式可读（返回 available:false 或正常），无写入。

### 7.2 前端只读 UI（模块 A 前端 + Mock UI 测试）

- 预演页展示：候选项（eligible/blocked 分组）、阻塞原因分类、来源证据、目标实体信息、formal 表清单（标注推测）、原始 payload 只读摘要、diff。
- **无任何正式写入控件**（无「执行晋升」「写入正式」按钮）。
- 409 冲突时显示冲突列表与「重新读取」按钮，不丢弃页面状态（验收 #2 前端）。
- 验收 #7：UI 只读展示，无直接正式写入控件（与模块 B 共享断言）。

### 7.3 真实端到端（模块 C）

见模块 C 验收清单：真实 FastAPI + 真实 Playwright + 独立临时库，覆盖上述 7 项；正式库 mtime/size 全程不变。

## 8. 实施顺序

1. 写本合同（本文件）。
2. 后端：新增 `promotion_preview_v2` 函数 + `app.add_api_route("/api/v2/staging/promotion-preview", ...)`（main.py 末尾路由区）；纯 SELECT 实现；不动既有路由语义。
3. 后端真实 HTTP 测试（§7.1）。
4. 前端：新增 `PromotionGate.tsx` 只读组件（模块 A 预演 + 模块 B 门禁共享），在 `App.tsx` 增加「晋升预演」tab；接入 `/v2/staging/promotion-preview`。
5. Mock UI 测试补只读断言。
6. 定向测试 → 全量回归（基线 192 + 新增）→ 前端构建 → 提交 → 普通推送 `origin dev/trae-review-workbench`。
7. 回填进度报告。
