# promotion_audits 表结构与版本化迁移合同（阶段六）

- 责任 Bot：HMS开发助理-DSH · 工作智能体：应用工程师 TRAE
- 任务编号：HMS-PARALLEL-006（阶段六）
- 分支：`dev/trae-review-workbench` · 基线 HEAD：`6d33ac8a961e7f8c79c783238a05dd26d545f76d`
- 裁决来源：ChatGPT 对阶段五未决问题 Q-3 / Q-4 / Q-6 / Q-7 / Q-8 的裁决（任务规格 §一）。
- 前置合同：`docs/review/HMS-PARALLEL-005/审计与决策码-合同.md`（阶段五定义表结构与 decision code，本轮只扩展认证字段与迁移合同，不改 decision code 语义）。

> **本轮状态（pending）**：本合同定义 `promotion_audits` 的表结构、关联键、索引与版本化迁移资产，并在**独立临时测试库**上完成迁移演练；**正式库物理建表必须经 Schema 迁移批准后启用**。`promotion_audits` 不属于已锁定的 54/62 表合同；本轮**不得**改动 `backend/schema.sql` / `schema_extension.sql` / `staging_schema.sql`，也不得将其悄悄加入既有合同；迁移资产以独立版本化文件表达（见 §4）。

> **阶段十一更新（依据 owner 裁决，非表结构变更）**：据 owner 对 Q-U06-1 / Q-U12-2 的裁决——先在与正式库同版本结构的临时库完成端到端迁移演练并留存证据，再由 owner 单独批准正式库 v1 迁移；每次迁移必须有 owner 书面批准，工具记录并校验 `approval_reference`，缺少引用时拒绝执行（退出码 + 中文信息）。本阶段已在 `tools/migrate_promotion_audits.py` 落实工具门禁与测试，**不开放正式库写入**，不修改本 v1 表结构语义。裁决与门禁语义见 `docs/review/HMS-PARALLEL-011/owner-14项裁决记录.md` 与 `合同与审批包Checklist更新说明.md` §3.3。

---

## 1. 范围与红线

- 本合同固定 `promotion_audits` 的表结构 / 字段 / 主键 / 关联键 / 索引 / CHECK，供后续（经批准后）在 formal 库建表与写入使用。
- 审计记录**归属 formal 数据库**，并与对应晋升写入处于**同一事务边界**（同 commit / 同 rollback）；不得放在独立、可与正式写入脱节的数据库中（Q-4 裁决）。
- **本轮不得**：在正式库 `CREATE TABLE promotion_audits`、向任何正式表插入审计行、写 formal、改 staging、改 `user_version`。
- 临时库迁移演练（§5）仅在显式指定的临时测试库上建表；演练结束清理；断言正式库 size/mtime/SHA256 不变。
- 不改锁定 Schema / CHECK / 业务规则 / 实体分类。

---

## 2. promotion_audits 表结构合同（v1）

### 2.1 DDL（合同级定义；正式建表须经批准）

迁移资产：`backend/migrations/promotion_audits_v1.sql`（本轮创建，标注「待 Schema 迁移批准后正式启用」）。

```sql
-- promotion_audits v1：staging→formal 晋升审计（归属 formal 库，与晋升写入同事务）
-- 本资产为版本化迁移合同；正式库物理建表须经 Schema 迁移批准。
CREATE TABLE IF NOT EXISTS promotion_audits (
  audit_id TEXT PRIMARY KEY NOT NULL,                       -- uuid，审计行唯一标识
  decided_at TEXT NOT NULL,                                 -- ISO 8601 UTC，决策时间
  environment TEXT NOT NULL,                                -- 'temp' | 'formal'，运行环境
  -- 认证主体（Q-3 裁决）：正式执行必须绑定外部认证主体；dry-run 仅展示，不作批准凭据
  principal_id TEXT,                                        -- 外部认证主体标识（正式必填；dry-run 可选展示）
  role TEXT,                                                -- 主体角色（正式必填；dry-run 可选展示）
  auth_source TEXT,                                         -- 认证来源（如 'feishu'/'internal'；正式必填）
  authenticated_at TEXT,                                    -- 认证时间 ISO UTC（正式必填；dry-run 可选展示）
  approval_reference TEXT,                                  -- 外部审批引用（审批单 ID/链接；正式必填）
  -- 操作者自由标识（仅展示，非鉴权凭据；与认证主体并存）
  operator TEXT NOT NULL DEFAULT '',                        -- 操作者标识（自由字符串）
  operator_role TEXT,                                       -- 操作者角色（自由字符串，非服务端鉴权）
  -- 关联键
  asset_id TEXT NOT NULL,                                   -- staging_assets.asset_id
  source_revision INTEGER NOT NULL,                         -- staging_asset_revisions.revision（决策快照）
  content_hash TEXT NOT NULL,                               -- canonical content hash（见映射注册表 Q-7 合同）
  idempotency_key TEXT NOT NULL,                            -- env:asset_id:source_revision:content_hash
  -- 决策
  decision TEXT NOT NULL,                                   -- decision code（锁定枚举，见阶段五审计合同 §4）
  reason TEXT,                                              -- 决策理由 / 阻塞摘要
  source_evidence_confirmed INTEGER NOT NULL DEFAULT 0,     -- 0/1：来源证据是否由操作者确认
  target_entity_id TEXT,                                    -- 解析到的 formal entities.id（无则 NULL）
  mapping_registry_id TEXT NOT NULL,                        -- 决策时使用的 registry id
  mapping_registry_version TEXT NOT NULL,                   -- 决策时使用的 registry 版本
  blockers_json TEXT NOT NULL DEFAULT '[]',                 -- 阻塞快照（JSON array）
  decision_codes_json TEXT NOT NULL DEFAULT '[]',           -- 命中的 decision code 列表（JSON array）
  formal_schema_version_at_decision INTEGER NOT NULL,       -- 决策时 formal user_version
  formal_db_identity TEXT,                                  -- 目标库标识（防误连错库）
  dry_run INTEGER NOT NULL DEFAULT 1,                       -- 0/1：dry-run 恒为 1
  result TEXT,                                              -- 'preview_only' | 后续 'applied' | 'rolled_back'
  conflict_json TEXT,                                       -- 冲突详情（revision 冲突等）
  UNIQUE (environment, asset_id, source_revision, content_hash)
);
CREATE INDEX IF NOT EXISTS idx_promotion_audits_asset ON promotion_audits (asset_id, source_revision);
CREATE INDEX IF NOT EXISTS idx_promotion_audits_idem ON promotion_audits (idempotency_key);
CREATE INDEX IF NOT EXISTS idx_promotion_audits_decided ON promotion_audits (decided_at);
```

### 2.2 字段约束（CHECK，在迁移资产与演练校验中声明）

- `dry_run IN (0, 1)`。
- `source_evidence_confirmed IN (0, 1)`。
- `environment IN ('temp', 'formal')`。
- `decision` ∈ 锁定枚举（`ready` / `needs_more_evidence` / `blocked` / `revision_conflict` / `already_applied`）。
- `decided_at` / `authenticated_at` 为可解析 ISO 8601 时间（写入侧校验；本轮不实现写入）。
- 认证字段（`principal_id` / `role` / `auth_source` / `authenticated_at` / `approval_reference`）在 `dry_run = 0` 时全部 NOT NULL（正式执行必须绑定认证主体）；`dry_run = 1` 时可空（仅展示）。该约束在应用层 / 写入侧强制，不在 DDL 中用复杂 CHECK 表达（避免 dry-run 预览行无法写入）；演练校验（§5.4）断言字段存在与类型正确。

### 2.3 关联键合同

- `(asset_id, source_revision)` → 逻辑外键到 `staging_asset_revisions(asset_id, revision)`（staging 库）；审计与 staging 不在同一物理库时为逻辑关联，不建物理 FK。
- `target_entity_id` → 逻辑关联 `entities.id`（formal 库）。
- `idempotency_key` = `environment + ':' + asset_id + ':' + source_revision + ':' + content_hash`；同键同内容 → `already_applied` / no-op。
- `UNIQUE(environment, asset_id, source_revision, content_hash)` 保证幂等去重。
- 每候选一条审计（manifest 批量按候选独立审计，不把整批当一条）。

---

## 3. 与阶段五表合同的差异（增量）

| 字段 | 阶段五 | 阶段六 | 原因 |
|---|---|---|---|
| `operator` / `operator_role` | 有（自由字符串） | 保留（仅展示） | 向后兼容 dry-run 预览 |
| `principal_id` / `role` / `auth_source` / `authenticated_at` / `approval_reference` | 无 | **新增**（可空） | Q-3：正式执行必须绑定外部认证主体；dry-run 展示但不作凭据 |
| `mapping_registry_version` | 有 | 保留；新增 `mapping_registry_id` | Q-7：content hash 绑定 registry id+version |
| 索引 | 仅 UNIQUE | 新增 asset/idem/decided 索引 | 审计查询性能（合同级，正式建表时一并创建） |

decision code 枚举、聚合优先级、blocker→decision 映射表**不变**（见阶段五《审计与决策码-合同》§4，本轮不动）。

---

## 4. 版本化迁移资产

### 4.1 位置与命名

- 迁移资产目录：`backend/migrations/`（新建；独立于锁定的 `backend/schema.sql` / `schema_extension.sql` / `staging_schema.sql`）。
- 资产文件：`backend/migrations/promotion_audits_v1.sql`（版本 `v1`）。
- 元数据表：`promotion_audit_migrations`（与 `promotion_audits` 同库，记录已应用迁移版本，用于幂等检测）：

```sql
CREATE TABLE IF NOT EXISTS promotion_audit_migrations (
  version TEXT PRIMARY KEY NOT NULL,   -- 'v1'
  applied_at TEXT NOT NULL,            -- ISO UTC
  description TEXT
);
```

### 4.2 版本演进规则

- 迁移版本号单调递增（`v1` → `v2` → …）；每个版本一个独立 SQL 资产文件。
- 修改 `promotion_audits` 结构 → 新增 `vN` 迁移文件（`ALTER TABLE` / 新建索引），不得原地改 `v1`。
- 新增字段必须可空或带默认值，保证历史审计行可读。
- 版本演进须更新本合同 §2 与未决问题清单。

### 4.3 pending 标注

`backend/migrations/promotion_audits_v1.sql` 顶部与本合同均标注：**「待 Schema 迁移批准后正式启用」**。在获批准前：
- 不得在正式库执行该迁移。
- 不得将该 SQL 拼入 `schema.sql` / `schema_extension.sql` / `staging_schema.sql`。
- 离线执行器与预览 API 不依赖该表存在（dry-run 审计预览为内存 JSON，不落库）。

---

## 5. 临时库迁移演练（本轮实现，不碰正式库）

### 5.1 工具

`tools/migrate_promotion_audits.py`：版本化迁移演练工具。

**安全红线（连接前强制校验）**：
- 仅接受显式 `--target-db <path>`（必须是已存在的临时测试库文件）。
- 目标路径若落在 formal shared data dir（`shared_data_dir(PROJECT_ROOT)`）内，或解析为正式库 `data/hms.db` → **连接前拒绝**（退出码非 0，不打开写连接）。
- 工具不创建新库、不从正式库拷贝；调用方负责提供独立临时 Schema 9 / formal-compatible 库（如由 `tools/migrate_schema9_temp.py` 生成的临时副本）。

**行为**：
- 幂等：检查 `promotion_audit_migrations` 中 `v1` 是否已应用 → 已应用则跳过，返回 `already_applied`。
- 事务：`BEGIN` → 执行 `promotion_audits_v1.sql`（建表 + 索引 + 元数据表 + 插入版本行）→ 完整性校验 → `COMMIT`；任一步失败 → `ROLLBACK`，目标库不残留半成品表。
- 校验：建表后用 `PRAGMA table_info(promotion_audits)` 断言列集合与非空/类型符合 §2.1；断言索引存在；`PRAGMA integrity_check` = ok；`PRAGMA foreign_key_check` 无违例。
- 返回：`{database, migration_version, status, tables_created, integrity_check}`。

### 5.2 演练测试（`tests/test_promotion_audits_migration.py`）

在独立临时 Schema 9 库（temp 或 formal-compatible 临时副本）上：
1. **建表成功**：执行迁移后 `promotion_audits` 表存在，列集合 / 主键 / UNIQUE / 索引与 §2.1 一致。
2. **幂等**：连续执行两次迁移 → 第二次返回 `already_applied`，表结构不变，无重复索引错误。
3. **失败回滚**：注入失败（如在事务内强制抛错）→ `ROLLBACK` 后目标库无 `promotion_audits` 半成品表、无 `promotion_audit_migrations` 残留，库恢复到迁移前状态。
4. **源库 / 正式库未触碰**：迁移演练前后，源临时库与正式库 `data/hms.db` 的 size / mtime / SHA256 不变；正式库 `sqlite_master` 无 `promotion_audits`。
5. **受保护路径拒绝**：目标指向 formal shared data dir 或正式库 → 连接前拒绝，目标库零变更。
6. **清理**：演练结束删除临时库。

---

## 6. 验收（合同一致性测试覆盖）

- `tests/test_promotion_audits_migration.py`：覆盖 §5.2 全部 6 项。
- `tests/test_promotion_audit_contract.py`（扩展）：`promotion_audits` 合同列集合包含新增认证字段；`build_audit_preview` 输出认证字段且 `dry_run=1` / `result=preview_only`。
- 迁移资产 `backend/migrations/promotion_audits_v1.sql` 存在且 DDL 与本合同 §2.1 逐列一致。
