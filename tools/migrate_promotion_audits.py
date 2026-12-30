"""Versioned migration drill for promotion_audits (TEMP-ONLY).

Applies ``backend/migrations/promotion_audits_v1.sql`` to an EXPLICITLY provided
temporary test database. The production / formal shared database is NEVER opened
for writing: a target path under the protected shared data dir (or equal to the
production db) is rejected BEFORE any connection is made.

Idempotent: a version already recorded in ``promotion_audit_migrations`` is a
no-op. Atomic: all DDL runs in one transaction; any failure rolls back so the
target is left without a half-created table.

This tool is a DRILL for the contract in
docs/review/HMS-PARALLEL-006/promotion_audits-表与迁移合同.md. It does NOT build
a database from scratch and does NOT touch the formal database.
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from backend.app.core.config import PROJECT_ROOT, shared_data_dir
from backend.app.services import storage

MIGRATION_VERSION = "v1"
MIGRATION_DESCRIPTION = "promotion_audits 表与索引初始建表（待 Schema 迁移批准后正式启用）"
MIGRATION_SQL_PATH = PROJECT_ROOT / "backend" / "migrations" / "promotion_audits_v1.sql"

# Column set the v1 migration must produce (validated after apply).
EXPECTED_COLUMNS = [
    "audit_id", "decided_at", "environment",
    "principal_id", "role", "auth_source", "authenticated_at", "approval_reference",
    "operator", "operator_role",
    "asset_id", "source_revision", "content_hash", "idempotency_key",
    "decision", "reason", "source_evidence_confirmed", "target_entity_id",
    "mapping_registry_id", "mapping_registry_version",
    "blockers_json", "decision_codes_json",
    "formal_schema_version_at_decision", "formal_db_identity",
    "dry_run", "result", "conflict_json",
]
EXPECTED_INDEXES = {
    "idx_promotion_audits_asset",
    "idx_promotion_audits_idem",
    "idx_promotion_audits_decided",
}

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_NOT_FOUND = 4
EXIT_SAFETY = 5
EXIT_NOT_FORMAL = 6
EXIT_UNEXPECTED = 1


class MigrationSafetyError(RuntimeError):
    """Target path is protected (formal/shared/production) — rejected pre-connect."""


class MigrationError(RuntimeError):
    """Migration failed structural validation or could not apply."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _protected_roots() -> list[Path]:
    roots = []
    sdd = shared_data_dir(PROJECT_ROOT)
    if sdd is not None:
        roots.append(sdd)
    roots.append(PROJECT_ROOT / "data")
    return [Path(p).resolve() for p in roots]


def _assert_safe_target(target: Path) -> None:
    resolved = target.resolve()
    for root in _protected_roots():
        try:
            resolved.relative_to(root)
        except ValueError:
            continue
        raise MigrationSafetyError(
            f"目标库 {resolved} 落在受保护目录 {root} 内（正式/共享数据目录），"
            "本工具仅允许显式临时测试库，连接前拒绝。")


def _table_exists(c, name: str) -> bool:
    return c.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone() is not None


def _index_names(c, table: str) -> set[str]:
    return {r[0] for r in c.execute(
        "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name=?", (table,))}


def _validate_structure(c) -> None:
    cols = {r["name"] for r in c.execute("PRAGMA table_info(promotion_audits)")}
    missing = set(EXPECTED_COLUMNS) - cols
    extra = cols - set(EXPECTED_COLUMNS)
    if missing or extra:
        raise MigrationError(f"promotion_audits 列结构不匹配；缺失={sorted(missing)} 多余={sorted(extra)}")
    idx = _index_names(c, "promotion_audits")
    missing_idx = EXPECTED_INDEXES - idx
    if missing_idx:
        raise MigrationError(f"promotion_audits 缺失索引：{sorted(missing_idx)}")
    if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise MigrationError("integrity_check 失败")
    if c.execute("PRAGMA foreign_key_check").fetchall():
        raise MigrationError("外键检查失败")


def _sql_statements() -> list[str]:
    text = MIGRATION_SQL_PATH.read_text(encoding="utf-8")
    stmts: list[str] = []
    for chunk in text.split(";"):
        # strip line comments per statement; our DDL has no ';' inside literals
        lines = [ln for ln in chunk.splitlines() if not ln.strip().startswith("--")]
        stmt = "\n".join(lines).strip()
        if stmt:
            stmts.append(stmt)
    return stmts


def migrate(target_db: Path, *, version: str = MIGRATION_VERSION,
            _inject_failure: bool = False) -> dict:
    """Apply the promotion_audits migration to a temp target DB. Atomic + idempotent.

    ``_inject_failure`` (test-only) raises after the DDL runs but before commit,
    exercising the rollback path.
    """
    target = Path(target_db)
    _assert_safe_target(target)
    if not target.is_file():
        raise FileNotFoundError(f"目标库不存在：{target}（本工具不新建库，需调用方提供临时 formal-compatible 库）")

    with closing(storage.connect(target)) as c:
        if not _table_exists(c, "entities"):
            raise MigrationError("目标库不是 formal-compatible（缺少 entities 表）")
        # idempotency: version already applied?
        if _table_exists(c, "promotion_audit_migrations"):
            row = c.execute(
                "SELECT 1 FROM promotion_audit_migrations WHERE version=?", (version,)).fetchone()
            if row is not None:
                _validate_structure(c)
                return {"database": str(target.resolve()), "migration_version": version,
                        "status": "already_applied", "tables_created": 0}
        statements = _sql_statements()
        try:
            c.execute("BEGIN IMMEDIATE")
            for stmt in statements:
                c.execute(stmt)
            if _inject_failure:
                raise RuntimeError("injected failure for rollback test")
            c.execute("INSERT OR IGNORE INTO promotion_audit_migrations(version, applied_at, description) "
                      "VALUES (?, ?, ?)", (version, _now(), MIGRATION_DESCRIPTION))
            _validate_structure(c)
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
        # re-open read-only to confirm persistence (drill integrity)
        with closing(storage.connect(target, readonly=True)) as ro:
            if not _table_exists(ro, "promotion_audits"):
                raise MigrationError("promotion_audits 未在重开后持久化")
            if ro.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise MigrationError("重开后 integrity_check 失败")
    return {"database": str(target.resolve()), "migration_version": version,
            "status": "applied", "tables_created": 1}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="migrate_promotion_audits",
        description="promotion_audits 版本化迁移演练（仅显式临时测试库；正式库连接前拒绝）")
    parser.add_argument("--target-db", type=Path, required=True, help="显式临时测试库路径（须已存在）")
    parser.add_argument("--version", type=str, default=MIGRATION_VERSION)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = migrate(args.target_db, version=args.version)
    except MigrationSafetyError as exc:
        sys.stderr.write(f"安全拒绝：{exc}\n")
        return EXIT_SAFETY
    except FileNotFoundError as exc:
        sys.stderr.write(f"{exc}\n")
        return EXIT_NOT_FOUND
    except MigrationError as exc:
        sys.stderr.write(f"迁移失败：{exc}\n")
        return EXIT_UNEXPECTED
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"未预期错误：{exc}\n")
        return EXIT_UNEXPECTED
    if not args.quiet:
        sys.stderr.write(f"promotion_audits 迁移演练完成：{result}\n")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
