"""CLI: map Schema 9 staging candidate assets (character snapshots, growth
events, acquisitions, ability/item instances) into existing business/narrative
tables in an ISOLATED temp database. Idempotent; candidate-only.

Safety: refuses to touch the formal shared database (data/hms.db) or the
Integration review library. Default target is the TRAE workspace temp DB.

Usage:
  python tools/map_candidate_characters.py --db <path> [--character 韩萧] [--dry-run]
  python tools/map_candidate_characters.py --character 韩萧   # uses TRAE temp DB
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.core.config import shared_data_dir, workspace_dev_data_dir
from backend.app.services import candidate_character_mapping as ccm

DEFAULT_DB = workspace_dev_data_dir() / "hms.db"
FORMAL_DB = shared_data_dir() / "hms.db"
INTEGRATION_DB = ROOT / "Runtime" / "DevData" / "Integration" / "hms.db"


def main():
    ap = argparse.ArgumentParser(description="Map candidate character assets (Task B)")
    ap.add_argument("--db", default=str(DEFAULT_DB), help="target temp DB path (isolated)")
    ap.add_argument("--character", default="", help="restrict mapping to one character name/key (e.g. 韩萧)")
    ap.add_argument("--dry-run", action="store_true", help="roll back; do not commit")
    ap.add_argument("--report", default="", help="write stats JSON to this path")
    args = ap.parse_args()

    target = Path(args.db).resolve()
    if target == FORMAL_DB.resolve():
        raise SystemExit(f"REFUSE: target is the formal database {FORMAL_DB}")
    if INTEGRATION_DB.exists() and target == INTEGRATION_DB.resolve():
        raise SystemExit(f"REFUSE: target is the Integration review library {INTEGRATION_DB}")
    if not target.is_file():
        raise SystemExit(f"target DB not found: {target}")

    con = sqlite3.connect(str(target))
    con.row_factory = sqlite3.Row
    uv = con.execute("PRAGMA user_version").fetchone()[0]
    print(f"target={target} user_version={uv} size={target.stat().st_size}")
    if uv != 9:
        raise SystemExit(f"REFUSE: target is not Schema 9 (user_version={uv})")

    flt = {args.character.strip()} if args.character.strip() else None
    try:
        stats = ccm.run_mapping(con, character_filter=flt)
        if args.dry_run:
            con.rollback()
            print("DRY-RUN: rolled back; nothing committed")
        else:
            con.commit()
            print("COMMITTED")
    except Exception as e:
        con.rollback()
        raise
    finally:
        con.close()

    print(json.dumps(stats, ensure_ascii=False, indent=2))
    if args.report:
        Path(args.report).write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"report written: {args.report}")


if __name__ == "__main__":
    main()
