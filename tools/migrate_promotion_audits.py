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
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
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
EXIT_APPROVAL = 7  # Q-U12-2：缺少 approval_reference 时拒绝执行

# 演练引用前缀：以此前缀开头的 approval_reference 明确标识为临时库演练用途，
# 不构成 owner 正式批准（合同：docs/review/HMS-PARALLEL-011/合同与审批包Checklist更新说明.md §3.3）。
DRILL_REFERENCE_PREFIX = "drill:"


class MigrationSafetyError(RuntimeError):
    """Target path is protected (formal/shared/production) — rejected pre-connect."""


class MigrationError(RuntimeError):
    """Migration failed structural validation or could not apply."""


class ApprovalReferenceMissing(RuntimeError):
    """Q-U12-2: approval_reference missing/empty — execution rejected before connect."""


def _normalize_approval_reference(value: str | None) -> str | None:
    if value is None:
        return None
    ref = value.strip()
    return ref or None


def _require_approval_reference(value: str | None) -> str:
    """Q-U12-2 gate: non-empty owner approval reference required to execute.

    A ``drill:<标识>`` reference is accepted for temp-library drills and does NOT
    constitute formal owner approval (contract §3.3). Raises before any DB connect.
    """
    ref = _normalize_approval_reference(value)
    if ref is None:
        raise ApprovalReferenceMissing(
            "缺少 approval_reference：每次迁移/演练须提供 owner 书面批准引用"
            "（含批准版本/执行窗口/回滚责任人）；临时库演练可使用 'drill:<标识>'，"
            "不构成正式批准。")
    return ref


def _approval_reference_kind(ref: str) -> str:
    return "drill" if ref.startswith(DRILL_REFERENCE_PREFIX) else "formal"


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
            approval_reference: str | None = None,
            _inject_failure: bool = False) -> dict:
    """Apply the promotion_audits migration to a temp target DB. Atomic + idempotent.

    ``approval_reference`` is recorded in the result when provided (Q-U12-2). The
    CLI entry enforces it is non-empty before calling; direct library callers
    (tests/internal drills) may omit it. ``_inject_failure`` (test-only) raises
    after the DDL runs but before commit, exercising the rollback path.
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
                        "status": "already_applied", "tables_created": 0,
                        "approval_reference": approval_reference,
                        "approval_reference_kind": _approval_reference_kind(approval_reference) if approval_reference else None}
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
            "status": "applied", "tables_created": 1,
            "approval_reference": approval_reference,
            "approval_reference_kind": _approval_reference_kind(approval_reference) if approval_reference else None}


def _data_fingerprint(c, tables: list[str]) -> dict[str, str]:
    fp: dict[str, str] = {}
    for t in sorted(tables):
        rows = [dict(r) for r in c.execute(f"SELECT * FROM {t} ORDER BY rowid")]
        fp[t] = hashlib.sha256(
            json.dumps(rows, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    return fp


def _drill_snapshot(path: Path) -> dict:
    with closing(storage.connect(path, readonly=True)) as c:
        tables = sorted({r[0] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")})
        return {
            "user_version": storage.version(c),
            "tables": tables,
            "row_counts": {t: c.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in tables},
            "data_fingerprint": _data_fingerprint(c, tables),
            "schema_signature": storage.schema_signature(c),
        }


def _safe_restore(backup: Path, target: Path) -> None:
    """Restore target from backup atomically: stage to a temp file, verify, then replace.

    A corrupt or un-restorable backup never overwrites the target — the target
    retains its current state.
    """
    with tempfile.TemporaryDirectory(prefix="hms-restore-") as tmp:
        staged = Path(tmp) / "restore.db"
        try:
            storage.copy_database(backup, staged)
        except Exception as exc:  # noqa: BLE001
            raise MigrationError(f"备份恢复拷贝失败：{exc}") from exc
        with closing(storage.connect(staged, readonly=True)) as c:
            if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise MigrationError("恢复目标完整性校验失败，拒绝覆盖原目标")
        os.replace(staged, target)


def backup_and_drill(target_db: Path, *, backup_dir: Path | None = None,
                     approval_reference: str | None = None,
                     _inject_failure: bool = False, _corrupt_backup: bool = False) -> dict:
    """Backup → migrate → verify → restore → verify-consistency drill (temp-only).

    Exercises the full formal-migration approval-package flow on an explicit
    temporary formal-compatible DB. ``_inject_failure`` rolls back the migration
    and asserts no half-state; ``_corrupt_backup`` verifies a damaged backup is
    refused and the target is not overwritten with garbage.
    """
    target = Path(target_db)
    _assert_safe_target(target)
    if not target.is_file():
        raise FileNotFoundError(f"目标库不存在：{target}")
    with closing(storage.connect(target, readonly=True)) as c:
        if not _table_exists(c, "entities"):
            raise MigrationError("目标库不是 formal-compatible（缺少 entities 表）")
        baseline = _drill_snapshot(target)

    with tempfile.TemporaryDirectory(prefix="hms-drill-") as tmp:
        bdir = Path(backup_dir) if backup_dir is not None else Path(tmp)
        # 1. backup
        backup = storage.make_backup(target, bdir, "pre-migration-drill")
        with closing(storage.connect(backup, readonly=True)) as bc:
            if bc.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise MigrationError("备份物理完整性检查失败")

        # 2a. injected-failure path: rollback must leave no half-state
        if _inject_failure:
            try:
                migrate(target, _inject_failure=True)
            except RuntimeError:
                pass  # expected: rollback exercised
            after_fail = _drill_snapshot(target)
            with closing(storage.connect(target, readonly=True)) as c:
                has_table = _table_exists(c, "promotion_audits")
            if has_table:
                raise MigrationError("注入失败后残留 promotion_audits 半成品表")
            if after_fail["tables"] != baseline["tables"]:
                raise MigrationError("回滚后表集合变化")
            if after_fail["row_counts"] != baseline["row_counts"]:
                raise MigrationError("回滚后行数变化")
            return {"status": "rolled_back", "baseline": baseline, "after": after_fail,
                    "approval_reference": approval_reference,
                    "approval_reference_kind": _approval_reference_kind(approval_reference) if approval_reference else None}

        # 2b. apply migration
        migrate(target)

        # 3. verify post-migration
        post = _drill_snapshot(target)
        new_tables = {"promotion_audits", "promotion_audit_migrations"}
        if set(post["tables"]) != set(baseline["tables"]) | new_tables:
            raise MigrationError("迁移后表集合不匹配")
        for t in baseline["tables"]:
            if post["row_counts"][t] != baseline["row_counts"][t]:
                raise MigrationError(f"既有表 {t} 行数变化")
            if post["data_fingerprint"][t] != baseline["data_fingerprint"][t]:
                raise MigrationError(f"既有表 {t} 数据指纹变化")
        if post["user_version"] != baseline["user_version"]:
            raise MigrationError("user_version 变化")
        with closing(storage.connect(target, readonly=True)) as c:
            _validate_structure(c)

        # 4. restore from backup
        if _corrupt_backup:
            backup.write_bytes(b"CORRUPT_BACKUP_FILE")
            try:
                _safe_restore(backup, target)
            except MigrationError:
                pass  # expected: corrupt backup refused
            else:
                raise MigrationError("损坏的备份应被拒绝，但恢复未报错")
            retained = _drill_snapshot(target)
            return {"status": "restore_skipped_corrupt_backup",
                    "post_migration": post, "retained": retained,
                    "approval_reference": approval_reference,
                    "approval_reference_kind": _approval_reference_kind(approval_reference) if approval_reference else None}

        _safe_restore(backup, target)

        # 5. verify restored == baseline (structure + data)
        restored = _drill_snapshot(target)
        if restored["tables"] != baseline["tables"]:
            raise MigrationError("恢复后表集合不匹配")
        if restored["row_counts"] != baseline["row_counts"]:
            raise MigrationError("恢复后行数不匹配")
        if restored["data_fingerprint"] != baseline["data_fingerprint"]:
            raise MigrationError("恢复后数据指纹不匹配")
        if restored["schema_signature"] != baseline["schema_signature"]:
            raise MigrationError("恢复后 schema 签名不匹配")
        with closing(storage.connect(target, readonly=True)) as c:
            if _table_exists(c, "promotion_audits"):
                raise MigrationError("恢复后 promotion_audits 仍存在")
        return {"status": "restored", "baseline": baseline,
                "post_migration": post, "restored": restored,
                "approval_reference": approval_reference,
                "approval_reference_kind": _approval_reference_kind(approval_reference) if approval_reference else None}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="migrate_promotion_audits",
        description="promotion_audits 版本化迁移演练（仅显式临时测试库；正式库连接前拒绝）")
    parser.add_argument("--target-db", type=Path, required=True, help="显式临时测试库路径（须已存在）")
    parser.add_argument("--version", type=str, default=MIGRATION_VERSION)
    parser.add_argument("--drill", action="store_true",
                        help="执行备份→迁移→校验→恢复→校验的完整演练（仅临时库）")
    parser.add_argument("--backup-dir", type=Path, default=None, help="演练备份目录（默认临时目录）")
    parser.add_argument("--approval-reference", type=str, default=None,
                        help="Q-U12-2：owner 书面批准引用（含批准版本/执行窗口/回滚责任人）；"
                             "临时库演练用 'drill:<标识>'（不构成正式批准）；缺少则拒绝执行")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    target = args.target_db
    # 优先级：受保护路径安全拒绝（EXIT_SAFETY）先于批准引用校验，绝不连接正式/共享库。
    try:
        _assert_safe_target(target)
    except MigrationSafetyError as exc:
        sys.stderr.write(f"安全拒绝：{exc}\n")
        return EXIT_SAFETY
    try:
        ref = _require_approval_reference(args.approval_reference)
    except ApprovalReferenceMissing as exc:
        sys.stderr.write(f"批准引用缺失：{exc}\n")
        return EXIT_APPROVAL
    try:
        if args.drill:
            result = backup_and_drill(target, backup_dir=args.backup_dir, approval_reference=ref)
        else:
            result = migrate(target, version=args.version, approval_reference=ref)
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
