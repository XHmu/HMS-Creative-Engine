"""Read-only audit for ability/equipment mappings in a temporary SQLite database or JSON batch."""
import argparse
import json
import sqlite3
from pathlib import Path
from contextlib import closing

KINDS = {"skill", "perk", "equipment", "specialty", "talent", "ability", "technique", "knowledge", "blueprint", "consumable", "material", "unknown"}
STATUSES = {"candidate", "needs_review", "approved", "rejected", "disputed", "unknown"}

def audit_records(records):
    findings = []
    for index, record in enumerate(records, 1):
        kind = record.get("entity_kind", record.get("kind", "unknown"))
        detail = record.get("detail") if isinstance(record.get("detail"), dict) else record
        if kind not in KINDS:
            findings.append({"index": index, "code": "unknown_entity_kind", "status": "needs_review"})
        if not record.get("source_type"):
            findings.append({"index": index, "code": "source_type_missing", "status": "unknown"})
        if record.get("source_type") == "canon" and record.get("canon_status") in {"fanon", "fanmade"}:
            findings.append({"index": index, "code": "canon_fanmade_conflict", "status": "needs_review"})
        if record.get("review_status", "unknown") not in STATUSES:
            findings.append({"index": index, "code": "review_status_invalid", "status": "needs_review"})
        if not record.get("evidence_refs") and not record.get("source_id") and not record.get("acquisition"):
            findings.append({"index": index, "code": "evidence_missing", "status": "pending_review"})
        if record.get("character_id") or record.get("subject"):
            if not record.get("acquisition") and not record.get("acquisition_event_id"):
                findings.append({"index": index, "code": "holder_without_acquisition_evidence", "status": "needs_review"})
        quality = detail.get("quality")
        if quality is not None and detail.get("quality_raw") is None:
            findings.append({"index": index, "code": "quality_raw_missing", "status": "needs_review"})
        for key, value in detail.items():
            if value == 0 and key not in {"explicit_zero", "quantity"} and detail.get("value_status") not in {"explicit_zero", "known"}:
                findings.append({"index": index, "code": "possible_unknown_as_zero", "field": key, "status": "needs_review"})
        if record.get("profession_id") and not record.get("profession_evidence_refs"):
            findings.append({"index": index, "code": "profession_link_without_evidence", "status": "needs_review"})
    return {"records": len(records), "findings": findings, "summary": {"finding_count": len(findings)}}

def audit_database(path):
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        valid_sources = {row["id"] for row in db.execute("SELECT id FROM source_references")} if "source_references" in tables else set()
        entity_links = {}
        field_links = {}
        if "entity_sources" in tables:
            for link in db.execute("SELECT entity_id,source_id,evidence_type,confidence FROM entity_sources"):
                if link["source_id"] in valid_sources: entity_links.setdefault(link["entity_id"], []).append(dict(link))
        if "field_provenance" in tables:
            for link in db.execute("SELECT entity_id,field_path,source_id,evidence_type FROM field_provenance"):
                if link["source_id"] in valid_sources: field_links.setdefault(link["entity_id"], []).append(dict(link))
        rows = []
        if "entities" in tables:
            for row in db.execute("SELECT id,name,entity_type,source_type,canon_status,metadata FROM entities WHERE entity_type IN ('skill','equipment')"):
                item = dict(row)
                try: item["detail"] = json.loads(item.pop("metadata") or "{}")
                except json.JSONDecodeError: item["detail"] = {}
                item["kind"] = item.pop("entity_type")
                item["evidence_refs"] = entity_links.get(item["id"], []) + field_links.get(item["id"], [])
                rows.append(item)
        report = audit_records(rows)
        report["database"] = str(Path(path).resolve())
        report["integrity_check"] = db.execute("PRAGMA integrity_check").fetchone()[0]
        report["foreign_key_violations"] = len(db.execute("PRAGMA foreign_key_check").fetchall())
        report["instance_counts"] = {table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in ("character_skill_instances", "character_equipment_instances") if table in tables}
        return report

def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--database", type=Path)
    group.add_argument("--json", dest="json_path", type=Path)
    args = parser.parse_args()
    if args.database:
        report = audit_database(args.database)
    else:
        report = audit_records(json.loads(args.json_path.read_text(encoding="utf-8")))
        report["input"] = str(args.json_path.resolve())
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report.get("integrity_check") not in (None, "ok") or report.get("foreign_key_violations", 0): return 3
    return 2 if report.get("findings") else 0

if __name__ == "__main__":
    raise SystemExit(main())
