-- promotion_audits v1: staging→formal 晋升审计表（归属 formal 库，与晋升写入同事务边界）
--
-- 状态：PENDING —— 本资产为版本化迁移合同，正式库物理建表须经 Schema 迁移批准。
--       在获批准前：不得在正式库执行；不得拼入 backend/schema.sql /
--       schema_extension.sql / staging_schema.sql；离线执行器与预览 API 不依赖该表。
--
-- 合同：docs/review/HMS-PARALLEL-006/promotion_audits-表与迁移合同.md §2/§4
-- 版本演进：修改表结构须新增 vN 迁移文件，不得原地修改本 v1。

CREATE TABLE IF NOT EXISTS promotion_audits (
  audit_id TEXT PRIMARY KEY NOT NULL,
  decided_at TEXT NOT NULL,
  environment TEXT NOT NULL,
  principal_id TEXT,
  role TEXT,
  auth_source TEXT,
  authenticated_at TEXT,
  approval_reference TEXT,
  operator TEXT NOT NULL DEFAULT '',
  operator_role TEXT,
  asset_id TEXT NOT NULL,
  source_revision INTEGER NOT NULL,
  content_hash TEXT NOT NULL,
  idempotency_key TEXT NOT NULL,
  decision TEXT NOT NULL,
  reason TEXT,
  source_evidence_confirmed INTEGER NOT NULL DEFAULT 0,
  target_entity_id TEXT,
  mapping_registry_id TEXT NOT NULL,
  mapping_registry_version TEXT NOT NULL,
  blockers_json TEXT NOT NULL DEFAULT '[]',
  decision_codes_json TEXT NOT NULL DEFAULT '[]',
  formal_schema_version_at_decision INTEGER NOT NULL,
  formal_db_identity TEXT,
  dry_run INTEGER NOT NULL DEFAULT 1,
  result TEXT,
  conflict_json TEXT,
  UNIQUE (environment, asset_id, source_revision, content_hash)
);

CREATE INDEX IF NOT EXISTS idx_promotion_audits_asset
  ON promotion_audits (asset_id, source_revision);
CREATE INDEX IF NOT EXISTS idx_promotion_audits_idem
  ON promotion_audits (idempotency_key);
CREATE INDEX IF NOT EXISTS idx_promotion_audits_decided
  ON promotion_audits (decided_at);

-- 迁移版本跟踪（与 promotion_audits 同库），用于幂等检测。
CREATE TABLE IF NOT EXISTS promotion_audit_migrations (
  version TEXT PRIMARY KEY NOT NULL,
  applied_at TEXT NOT NULL,
  description TEXT
);
