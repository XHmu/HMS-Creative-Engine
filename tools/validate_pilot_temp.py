"""Read-only integrity and count report for the PILOT temporary database."""
import json, sqlite3, sys
from pathlib import Path

db = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1].parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"
if not db.is_file():
    raise SystemExit(f"temporary database not found: {db}")
with sqlite3.connect(db) as conn:
    report = {
        "database": str(db.resolve()),
        "integrity_check": conn.execute("PRAGMA integrity_check").fetchone()[0],
        "foreign_key_violations": len(conn.execute("PRAGMA foreign_key_check").fetchall()),
        "counts": {},
    }
    for table in ("entities", "source_references", "character_snapshots", "growth_events", "skills", "equipment"):
        report["counts"][table] = conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    report["mapping_quality"] = {
        "profession_source_linked": conn.execute("SELECT count(DISTINCT e.id) FROM entities e JOIN entity_sources s ON s.entity_id=e.id WHERE e.entity_type='profession'").fetchone()[0],
        "profession_source_pending_review": conn.execute("SELECT count(*) FROM entities e LEFT JOIN entity_sources s ON s.entity_id=e.id WHERE e.entity_type='profession' AND s.entity_id IS NULL").fetchone()[0],
        "skill_source_linked": conn.execute("SELECT count(DISTINCT e.id) FROM entities e JOIN entity_sources s ON s.entity_id=e.id WHERE e.entity_type='skill'").fetchone()[0],
        "equipment_source_linked": conn.execute("SELECT count(DISTINCT e.id) FROM entities e JOIN entity_sources s ON s.entity_id=e.id WHERE e.entity_type='equipment'").fetchone()[0],
        "growth_events_source_linked": conn.execute("SELECT count(*) FROM growth_events WHERE source_id IS NOT NULL").fetchone()[0],
        "character_profession_instances": {"count": conn.execute("SELECT count(*) FROM character_professions").fetchone()[0], "status": "not_provided_by_delivery_package"},
        "character_skill_instances": {"count": conn.execute("SELECT count(*) FROM character_skill_instances").fetchone()[0], "status": "not_provided_by_delivery_package"},
        "character_equipment_instances": {"count": conn.execute("SELECT count(*) FROM character_equipment_instances").fetchone()[0], "status": "not_provided_by_delivery_package"},
    }
    conflict = db.parent / "pilot_conflicts.json"
    report["profession_conflicts"] = len(json.loads(conflict.read_text(encoding="utf-8"))) if conflict.is_file() else 0
print(json.dumps(report, ensure_ascii=False, indent=2))
if report["integrity_check"] != "ok" or report["foreign_key_violations"]:
    raise SystemExit(2)

