"""Ensure the temporary Schema 9 library carries the current candidate business projection.

Repeatable, idempotent startup preparation step used by ``start_temp.bat``
(after ``prepare_fullbook_temp.py`` and before ``launcher.py``):

- Never creates, rebuilds, migrates or overwrites the database.  When the
  database already exists (full-book 42,606 assets + review revisions + user
  work) it is only enriched by the candidate business projection.
- Tracks the applied projection by transform version + a digest of the latest
  staging revision of every mapped asset kind.  If nothing changed, the
  database is not touched at all.
- Reuses the authoritative Task A/B mapping code
  (``temp_business.materialize`` + ``candidate_character_mapping.run_mapping``)
  and preserves user-edited entities, history and all staging revisions.
- Never touches the formal shared database (``data/hms.db``).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.core.config import shared_data_dir, workspace_dev_data_dir
from backend.app.services import candidate_character_mapping as ccm
from backend.app.services import temp_business

PROJECTION_RUN_ID = "temp-business-projection-v2"
PROJECTION_VERSION = "temp-business-projection-2.0"
MAPPED_KINDS = tuple(sorted(
    set(temp_business.DEFINITION_KINDS) | {
        "character_snapshot", "growth_event", "acquisition_candidate",
        "ability_instance_candidate", "item_instance_candidate",
    }
))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _source_digest(c: sqlite3.Connection) -> tuple[str, dict]:
    hasher = hashlib.sha256()
    hasher.update(PROJECTION_VERSION.encode("utf-8"))
    hasher.update(temp_business.TRANSFORM_VERSION.encode("utf-8"))
    hasher.update(ccm.TRANSFORM_VERSION.encode("utf-8"))
    placeholders = ",".join("?" * len(MAPPED_KINDS))
    rows = c.execute(
        "SELECT a.asset_id, coalesce(r.revision,0), coalesce(r.disposition,''), coalesce(r.candidate_json,''), "
        "a.original_payload_json, a.row_sha256 "
        "FROM staging_assets a LEFT JOIN staging_asset_revisions r ON r.asset_id=a.asset_id "
        "AND r.revision=(SELECT max(revision) FROM staging_asset_revisions WHERE asset_id=a.asset_id) "
        f"WHERE a.kind IN ({placeholders}) ORDER BY a.asset_id",
        MAPPED_KINDS).fetchall()
    max_revision = 0
    dispositions: dict[str, int] = {}
    for asset_id, revision, disposition, candidate_json, original_payload, row_sha in rows:
        hasher.update(asset_id.encode("utf-8"))
        hasher.update(b"\x1f")
        hasher.update(str(revision).encode("utf-8"))
        hasher.update(b"\x1f")
        hasher.update((disposition or "").encode("utf-8"))
        hasher.update(b"\x1f")
        hasher.update((candidate_json or "").encode("utf-8"))
        hasher.update(b"\x1f")
        hasher.update((original_payload or "").encode("utf-8"))
        hasher.update(b"\x1f")
        hasher.update((row_sha or "").encode("utf-8"))
        hasher.update(b"\n")
        max_revision = max(max_revision, int(revision or 0))
        dispositions[disposition or "none"] = dispositions.get(disposition or "none", 0) + 1
    return hasher.hexdigest(), {
        "mapped_assets": len(rows),
        "max_revision": max_revision,
        "dispositions": dict(sorted(dispositions.items())),
    }


def _package_sha(c: sqlite3.Connection) -> str:
    row = c.execute("SELECT sha256 FROM staging_packages LIMIT 1").fetchone()
    if row and row[0]:
        return row[0]
    row = c.execute("SELECT package_sha256 FROM staging_assets LIMIT 1").fetchone()
    if row and row[0]:
        return row[0]
    raise RuntimeError("staging_packages/staging_assets 缺少 package_sha256，无法登记业务投影版本")


def _marker(c: sqlite3.Connection):
    row = c.execute(
        "SELECT transform_version, summary_json, status FROM staging_import_runs WHERE id=?",
        (PROJECTION_RUN_ID,)).fetchone()
    if not row:
        return None
    try:
        summary = json.loads(row[1] or "{}")
    except (TypeError, ValueError):
        summary = {}
    return {"transform_version": row[0], "summary": summary, "status": row[2]}


def _counts(c: sqlite3.Connection) -> dict:
    def q(sql: str) -> int:
        try:
            return c.execute(sql).fetchone()[0]
        except sqlite3.Error:
            return 0
    return {
        "schema_version": c.execute("PRAGMA user_version").fetchone()[0],
        "staging_assets": q("SELECT count(*) FROM staging_assets"),
        "staging_asset_revisions": q("SELECT count(*) FROM staging_asset_revisions"),
        "entities": q("SELECT count(*) FROM entities"),
        "source_references": q("SELECT count(*) FROM source_references"),
        "character_snapshots": q("SELECT count(*) FROM character_snapshots"),
        "narrative_events": q("SELECT count(*) FROM narrative_events"),
        "narrative_possessions": q("SELECT count(*) FROM narrative_possessions"),
        "acquisition_events": q("SELECT count(*) FROM acquisition_events"),
    }


def prepare(db_path: Path, *, force: bool = False) -> dict:
    target = Path(db_path).resolve()
    if target == (shared_data_dir(ROOT) / "hms.db").resolve():
        raise ValueError(f"拒绝写入正式共享数据库：{target}")
    if not target.is_file():
        raise FileNotFoundError(f"临时数据库不存在：{target}")

    c = sqlite3.connect(str(target), timeout=1.0)
    c.row_factory = sqlite3.Row
    try:
        c.execute("PRAGMA foreign_keys=ON")
        version = c.execute("PRAGMA user_version").fetchone()[0]
        if version != 9:
            raise RuntimeError(f"目标不是 Schema 9 临时库（user_version={version}）：{target}")
        tables = {r[0] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        if not {"staging_assets", "staging_asset_revisions", "staging_import_runs"} <= tables:
            raise RuntimeError(f"缺少 staging 表，非完整临时库：{target}")
        before = _counts(c)
        if before["staging_assets"] <= 0 or before["staging_asset_revisions"] < before["staging_assets"]:
            raise RuntimeError(f"临时库资产/修订不完整，拒绝写入业务投影：{target}")
        digest, digest_meta = _source_digest(c)
        marker = _marker(c)
        if (not force and marker and marker["status"] == "succeeded"
                and marker["transform_version"] == PROJECTION_VERSION
                and marker["summary"].get("source_digest") == digest):
            return {
                "database": str(target), "action": "up_to_date",
                "projection_version": PROJECTION_VERSION,
                "source_digest": digest,
                "digest_meta": digest_meta,
                "counts": before,
            }

        now = _now()
        c.execute("BEGIN IMMEDIATE")
        try:
            task_a = temp_business.materialize(c)
            task_b = ccm.run_mapping(c)
            after = _counts(c)
            if (after["staging_assets"] != before["staging_assets"]
                    or after["staging_asset_revisions"] != before["staging_asset_revisions"]):
                raise RuntimeError("业务投影改动了 staging 资产或修订数量，已回滚")
            summary = {
                "projection_version": PROJECTION_VERSION,
                "source_digest": digest,
                "digest_meta": digest_meta,
                "applied_at": now,
                "transform_versions": {
                    "definitions": temp_business.TRANSFORM_VERSION,
                    "characters": ccm.TRANSFORM_VERSION,
                },
                "counts": after,
                "task_a": {k: v for k, v in task_a.items() if k != "materialized_at"},
                "task_b": task_b,
            }
            package_sha = _package_sha(c)
            c.execute(
                "INSERT INTO staging_import_runs(id,package_sha256,transform_version,status,"
                "started_at,finished_at,summary_json) VALUES(?,?,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET package_sha256=excluded.package_sha256,"
                "transform_version=excluded.transform_version,status='succeeded',"
                "finished_at=excluded.finished_at,summary_json=excluded.summary_json",
                (PROJECTION_RUN_ID, package_sha, PROJECTION_VERSION, "succeeded",
                 now, now, json.dumps(summary, ensure_ascii=False, allow_nan=False)))
            c.commit()
        except Exception:
            c.rollback()
            raise
        return {
            "database": str(target), "action": "projected",
            "projection_version": PROJECTION_VERSION,
            "source_digest": digest,
            "digest_meta": digest_meta,
            "counts": after,
            "task_a": {k: v for k, v in task_a.items() if k != "materialized_at"},
            "task_b_db_counts": task_b.get("db_counts", {}),
        }
    finally:
        c.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="准备临时 Schema 9 库的候选业务映射投影（不覆盖既有库）")
    parser.add_argument("--db", type=Path, default=workspace_dev_data_dir(ROOT) / "hms.db",
                        help="临时数据库路径（默认：当前工作区临时数据目录 hms.db）")
    parser.add_argument("--force", action="store_true", help="忽略版本/摘要标记，强制重新同步一次投影")
    args = parser.parse_args()
    try:
        report = prepare(args.db, force=args.force)
    except Exception as exc:
        print(json.dumps({"action": "failed", "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
