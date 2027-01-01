"""Provision the persistent full-book Schema 9 temp library, once.

Builds the workspace temp database from the canon assets archive
(``HMS-CANON-ASSETS-001.zip``, 42,606 records) only when the target database
does not exist yet.  The database lives at ``workspace_dev_data_dir()/hms.db``
(the same path ``start_temp.bat`` / the environment switcher use), so the owner
reaches the full-book library through the existing temp entry without any extra
runtime environment.

Startup states (HMS-INTEGRATION-002 E):
- Missing database: build the full-book Schema 9 staging library.
- Existing valid full-book Schema 9 library: leave untouched, start directly.
- Existing partial Schema 9 assets / review records: never overwrite or
  auto-backfill; report the actual counts and keep the file unchanged.
- Old-version, empty placeholder or unrecognized database: never replace or
  migrate; report the actual state, keep the original file, and refuse startup.

Safety invariants:
- Never opens or writes the formal shared database (``data/hms.db``).  A target
  inside the shared data directory is rejected outright.
- Never modifies an existing database of any kind; the library is only built
  when the target path does not exist.  ``storage.initialize()`` preserves an
  existing Schema 9 database, so the library is never rebuilt on server startup.
- Original assets are immutable: ``preview_canon_assets_schema002`` inserts each
  asset into ``staging_assets`` with its original payload and seeds revision 1
  as ``unreviewed``.  No candidate is auto-accepted.
"""
import argparse
import json
import sys
import zipfile
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from backend.app.core.config import shared_data_dir, workspace_dev_data_dir
from backend.app.services import storage
import preview_canon_assets_schema002 as preview

ASSET_ZIP = ROOT.parent / "Assets" / "重要资源" / "HMS-CANON-ASSETS-001.zip"

_record_count_cache = {}


def _expected_records(asset_zip):
    """Count data records in the read-only canon assets archive."""
    asset_zip = Path(asset_zip).resolve()
    stat = asset_zip.stat()
    key = (str(asset_zip), stat.st_size, stat.st_mtime_ns)
    if key in _record_count_cache:
        return _record_count_cache[key]
    with zipfile.ZipFile(asset_zip) as archive:
        count = 0
        for name in archive.namelist():
            if name.endswith(".jsonl") and "/data/" in name:
                count += sum(1 for line in archive.read(name).decode("utf8").splitlines() if line.strip())
    _record_count_cache[key] = count
    return count


def _inspect(db_path):
    """Return read-only metadata about an existing database without modifying it."""
    try:
        with closing(storage.connect(db_path, readonly=True)) as c:
            version = storage.version(c)
            names = {r[0] for r in c.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            def count(table):
                return c.execute(f"SELECT count(*) FROM {table}").fetchone()[0] if table in names else 0
            return {
                "readable": True,
                "schema_version": version,
                "table_count": len(names),
                "staging_assets": count("staging_assets"),
                "revisions": count("staging_asset_revisions"),
                "entities": count("entities"),
                "has_staging_tables": {"staging_assets", "staging_asset_revisions"} <= names,
            }
    except Exception as exc:
        return {"readable": False, "error": str(exc)}


def _classify(info, expected):
    if not info.get("readable"):
        return "unreadable", "无法识别的数据库（无法只读打开）"
    version = info.get("schema_version")
    if version != storage.SCHEMA9_VERSION:
        return f"unsupported_version_{version}", f"旧版或非 Schema 9 数据库（user_version={version}）"
    if not info.get("has_staging_tables") or info.get("table_count", 0) < storage.SCHEMA9_TEMP_TABLE_COUNT:
        return "incomplete_schema9", "Schema 9 数据库表结构不完整"
    assets = info.get("staging_assets", 0)
    revisions = info.get("revisions", 0)
    if assets == expected and revisions >= assets:
        return "full_schema9", f"有效全书 Schema 9 临时库（{assets} 条资产，{revisions} 条修订）"
    if assets > 0 or revisions > 0 or info.get("entities", 0) > 0:
        return "partial_schema9", (
            f"部分资料或审核记录（资产 {assets} 条、修订 {revisions} 条、实体 {info.get('entities', 0)} 条，"
            f"全书预期 {expected} 条）"
        )
    return "empty_schema9", "空占位 Schema 9 数据库（无资产与审核记录）"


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

    if output.exists() or output.is_symlink():
        expected = _expected_records(asset_zip)
        info = _inspect(output)
        state, description = _classify(info, expected)
        report = {
            "database": str(output),
            "state": state,
            "description": description,
            "expected_records": expected,
            "schema_version": info.get("schema_version"),
            "staging_assets": info.get("staging_assets", 0),
            "revisions": info.get("revisions", 0),
            "entities": info.get("entities", 0),
        }
        if state == "full_schema9":
            report["action"] = "already_prepared"
            report["start_allowed"] = True
            report["message"] = "已存在有效全书 Schema 9 临时库，直接启动，不重新制备。"
        elif state == "partial_schema9":
            report["action"] = "partial_preserved"
            report["start_allowed"] = True
            report["message"] = "现有临时库只有部分资料或审核记录：不覆盖、不自动补录，保留现有数据并继续启动。"
        else:
            report["action"] = "incompatible_preserved"
            report["start_allowed"] = False
            report["message"] = "现有临时库为旧版、空占位或无法识别的数据库：不替换、不迁移，已保留原文件，停止启动。"
        return report

    output.parent.mkdir(parents=True, exist_ok=True)
    report = preview.preview(str(asset_zip), str(output))
    info = _inspect(output)
    expected = _expected_records(asset_zip)
    return {
        "database": str(output),
        "action": "built",
        "state": "created_full_schema9",
        "description": "已制备全书 Schema 9 临时库",
        "start_allowed": True,
        "expected_records": expected,
        "schema_version": info.get("schema_version"),
        "staging_assets": info.get("staging_assets", 0),
        "revisions": info.get("revisions", 0),
        "records": report.get("records"),
        "integrity_check": report.get("integrity_check"),
    }


def main():
    parser = argparse.ArgumentParser(description="制备持久化全书 Schema 9 临时资料库（仅在缺失时构建，已存在则保留不覆盖）")
    parser.add_argument("--output", type=Path, default=None, help="目标数据库路径（默认：工作区临时数据目录 hms.db）")
    parser.add_argument("--asset-zip", type=Path, default=ASSET_ZIP, help="原著资产包路径")
    args = parser.parse_args()
    try:
        report = prepare(args.output, args.asset_zip)
    except Exception as exc:
        print(json.dumps({"action": "failed", "start_allowed": False, "message": str(exc)}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report.get("start_allowed", True):
        print(report.get("message", "现有数据库未被修改，停止启动。"), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
