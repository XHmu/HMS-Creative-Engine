"""Provision the persistent full-book Schema 9 temp library, once.

Builds the workspace temp database from the canon assets archive
(``HMS-CANON-ASSETS-001.zip``, 42,606 records) when it does not already contain
staging assets.  The database lives at ``workspace_dev_data_dir()/hms.db`` (the
same path ``start_temp.bat`` / the environment switcher use), so the owner
reaches the full-book library through the existing temp entry without any extra
runtime environment.

Safety invariants:
- Never opens or writes the formal shared database (``data/hms.db``).  A target
  inside the shared data directory is rejected outright.
- Never overwrites a database that already holds staging assets: review work and
  revision history are preserved across restarts.  A pre-existing database that
  is not a populated Schema 9 staging library is left untouched and the tool
  refuses to run (fail loud) so corrupt or unrelated data is never destroyed.
- The import is idempotent: once prepared, repeated runs are a no-op that only
  reports the existing state.  ``storage.initialize()`` preserves an existing
  Schema 9 database, so the library is never rebuilt on server startup.
- Original assets are immutable: ``preview_canon_assets_schema002`` inserts each
  asset into ``staging_assets`` with its original payload and seeds revision 1
  as ``unreviewed``.  No candidate is auto-accepted.
"""
import argparse
import json
import os
import sys
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from backend.app.core.config import shared_data_dir, workspace_dev_data_dir
from backend.app.services import storage
import preview_canon_assets_schema002 as preview

ASSET_ZIP = ROOT.parent / "Assets" / "重要资源" / "HMS-CANON-ASSETS-001.zip"


def _inspect(db_path):
    """Return (user_version, staging_count, entity_count) or (None, None, None) if unreadable."""
    try:
        with closing(storage.connect(db_path, readonly=True)) as c:
            version = storage.version(c)
            names = {r[0] for r in c.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            staging = c.execute("SELECT count(*) FROM staging_assets").fetchone()[0] if "staging_assets" in names else 0
            entities = c.execute("SELECT count(*) FROM entities").fetchone()[0] if "entities" in names else 0
            return version, staging, entities
    except Exception:
        return None, None, None


def prepare(output=None, asset_zip=ASSET_ZIP):
    output = Path(output).resolve() if output else (workspace_dev_data_dir(ROOT) / "hms.db")
    asset_zip = Path(asset_zip).resolve()
    formal = shared_data_dir(ROOT).resolve()
    try:
        output.relative_to(formal)
    except ValueError:
        pass
    else:
        raise ValueError("目标数据库不得位于正式共享数据目录内：" + str(output))
    for suffix in ("-wal", "-shm"):
        if Path(str(output) + suffix).exists():
            raise RuntimeError("目标数据库存在 WAL/SHM 文件，疑似有程序正在使用，请先关闭：" + str(output))
    if not asset_zip.is_file():
        raise FileNotFoundError("原著资产包不存在：" + str(asset_zip))

    if output.exists():
        version, staging, entities = _inspect(output)
        if version == 9 and (staging or 0) > 0:
            return {"database": str(output), "action": "already_prepared",
                    "schema_version": version, "staging_assets": staging,
                    "revisions": _revision_count(output)}
        if (entities or 0) > 0 or (staging or 0) > 0:
            raise FileExistsError(
                "目标数据库已存在且含数据（user_version="
                f"{version}, entities={entities}, staging_assets={staging}），"
                "拒绝覆盖以保护现有数据。如需重建，请先手动备份并删除该文件：" + str(output))
        # Empty placeholder database (e.g. a bare Schema 8 created by a previous
        # startup): preserve it out of the way, then build the full-book library.
        import datetime
        backup = output.with_name(output.name + ".empty-backup-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
        os.replace(output, backup)

    output.parent.mkdir(parents=True, exist_ok=True)
    report = preview.preview(str(asset_zip), str(output))
    version, staging, entities = _inspect(output)
    return {"database": str(output), "action": "built",
            "schema_version": version, "staging_assets": staging,
            "revisions": _revision_count(output),
            "records": report.get("records"), "integrity_check": report.get("integrity_check")}


def _revision_count(db_path):
    with closing(storage.connect(db_path, readonly=True)) as c:
        names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "staging_asset_revisions" not in names:
            return 0
        return c.execute("SELECT count(*) FROM staging_asset_revisions").fetchone()[0]


def main():
    parser = argparse.ArgumentParser(description="制备持久化全书 Schema 9 临时资料库（仅在缺失时构建，已存在则保留不覆盖）。")
    parser.add_argument("--output", type=Path, default=None, help="目标数据库路径（默认：工作区临时数据目录 hms.db）")
    parser.add_argument("--asset-zip", type=Path, default=ASSET_ZIP, help="原著资产包路径")
    args = parser.parse_args()
    print(json.dumps(prepare(args.output, args.asset_zip), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
