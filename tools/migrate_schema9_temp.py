"""Build a Schema 9 catalog/staging database from a disposable Schema 8 copy.

This tool never opens the configured formal database for writing. The source and
destination paths must be supplied explicitly or resolve to HMS-Temp-Data.
"""
import argparse, os, sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZipFile
from backend.app.services import storage
from backend.app.core.config import shared_data_dir

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "backend" / "schema.sql"
CONTRACT = ROOT / "HMS-Temp-Data" / "schema002-review" / "HMS-SCHEMA-002"
CONTRACT_ZIP = ROOT.parent / "Assets" / "閲嶈璧勬簮" / "HMS-SCHEMA-002.zip"

def contract_sql(name: str) -> str:
    local = CONTRACT / name
    if local.is_file():
        return local.read_text(encoding="utf-8")
    if CONTRACT_ZIP.is_file():
        with ZipFile(CONTRACT_ZIP) as archive:
            member = next((item for item in archive.namelist() if item.endswith("/" + name)), None)
            if member:
                return archive.read(member).decode("utf-8")
    raise FileNotFoundError(f"Schema 002 contract file not found: {name}")

def copy_and_migrate(source: Path, destination: Path, *, include_staging: bool = True) -> dict:
    source = source.resolve(); destination = destination.resolve()
    if not source.is_file(): raise FileNotFoundError(source)
    if source == destination: raise ValueError("source and destination must differ")
    destination.parent.mkdir(parents=True, exist_ok=True)
    formal_data = shared_data_dir(ROOT)
    try:
        destination.relative_to(formal_data)
    except ValueError:
        pass
    else:
        raise ValueError("destination must remain outside the formal shared data directory")
    with closing(storage.connect(source, readonly=True)) as source_db:
        source_db.execute("PRAGMA integrity_check")
        if source_db.execute("PRAGMA user_version").fetchone()[0] != 8:
            raise ValueError("only Schema 8 sources are supported")
        if source_db.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("source database has foreign key violations")
        source_names = {row[0] for row in source_db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("destination already exists; refusing to overwrite")
    candidate = destination.with_name(destination.name + ".partial")
    if candidate.exists():
        candidate.unlink()
    try:
        storage.copy_database(source, candidate)
        with closing(storage.connect(candidate)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript(contract_sql("schema_extension.sql"))
            db.executescript(contract_sql("seed_contract.sql"))
            created_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
            db.execute("""INSERT INTO entity_context(entity_id,continuity_id,identity_status,created_at)
                       SELECT e.id,'cont_legacy_unresolved','legacy_unresolved',?
                       FROM entities e
                       WHERE NOT EXISTS (SELECT 1 FROM entity_context x WHERE x.entity_id=e.id)""", (created_at,))
            if include_staging:
                db.executescript(contract_sql("staging_schema.sql"))
            db.execute("PRAGMA user_version=9")
            integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
            foreign_keys = db.execute("PRAGMA foreign_key_check").fetchall()
            names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            expected = set(storage.schema9_tables(tuple(source_names), include_staging=include_staging))
            if integrity != "ok" or foreign_keys:
                raise ValueError(f"Schema 9 integrity validation failed: integrity={integrity}, foreign_keys={len(foreign_keys)}")
            if names != expected:
                raise ValueError(f"Schema 9 table contract mismatch; missing={sorted(expected - names)}, unknown={sorted(names - expected)}")
            tables = len(names)
            db.commit()
        with closing(storage.connect(candidate, readonly=True)) as reopened:
            if reopened.execute("PRAGMA user_version").fetchone()[0] != 9:
                raise ValueError("Schema 9 migration did not persist after reopen")
            if reopened.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or reopened.execute("PRAGMA foreign_key_check").fetchall():
                raise ValueError("Schema 9 migration failed reopen integrity check")
        os.replace(candidate, destination)
    except Exception:
        try:
            candidate.unlink()
        except FileNotFoundError:
            pass
        raise
    return {"database": str(destination), "schema_version": 9, "environment": "temp" if include_staging else "formal-compatible", "tables": tables,
            "integrity_check": integrity, "foreign_key_violations": len(foreign_keys)}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--formal", action="store_true", help="build a 54-table formal-compatible copy without staging tables")
    args = parser.parse_args()
    print(copy_and_migrate(args.source, args.destination, include_staging=not args.formal))

if __name__ == "__main__": main()

