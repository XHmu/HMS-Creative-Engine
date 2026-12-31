"""Read-only preview for the PILOT 001-100 JSONL delivery package."""
import json, sys
from pathlib import Path

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1].parent / "Staging" / "batches" / "pilot-001-100" / "HMS-PILOT-001-100-完整数据交付包"
if not root.is_dir():
    raise SystemExit(f"preview package directory not found: {root}")
folders = {"001-050": root / "001-050" / "pilot_001-050_V2", "051-100": root / "051-100" / "pilot_051-100"}
names = {"001-050": {"main":"pilot_v2_001-050.jsonl","snapshot":"character_snapshots.jsonl","growth":"growth_events.jsonl","profession":"profession_paths.jsonl","skill":"skills.jsonl","equipment":"equipment.jsonl"}, "051-100": {"main":"pilot_051-100.jsonl","snapshot":"character_snapshots_051-100.jsonl","growth":"growth_events_051-100.jsonl","profession":"profession_paths_051-100.jsonl","skill":"skills_051-100.jsonl","equipment":"equipment_051-100.jsonl"}}
report = {"root": str(root.resolve()), "batches": {}, "totals": {}, "duplicate_ids": {}, "profession_conflicts": [], "field_structure_differences": {}, "association_quality": {"skill_profession": {"status":"unknown/not_provided", "reason":"投影记录没有明确 profession_id，未使用名称相似度推断"}, "equipment_profession": {"status":"unknown/not_provided", "reason":"投影记录没有明确 profession_id，未使用名称相似度推断"}}, "resolution_policy": {"safe_to_merge": ["main", "snapshot", "growth"], "manual_review": ["profession_conflicts", "skill_structure", "equipment_structure"], "preserve_raw_records": True}, "manual_review": []}
all_ids = {}
for batch, folder in folders.items():
    result = {}
    for kind, filename in names[batch].items():
        rows = [json.loads(line) for line in (folder / filename).read_text(encoding="utf-8").splitlines() if line.strip()]
        result[kind] = len(rows)
        key = {"main":"record_id","snapshot":"snapshot_id","growth":"event_id","profession":"profession_id","skill":"skill_id","equipment":"equipment_id"}[kind]
        ids = [str(row.get(key)) for row in rows if row.get(key) is not None]
        all_ids.setdefault(kind, []).extend((value, batch) for value in ids)
        result[kind + "_missing_evidence"] = sum(not any(row.get(k) is not None for k in ("evidence","source_chapters","chapter","source_record_id")) for row in rows)
        result[kind + "_manual_review"] = sum(str(row.get("source_type","")).upper() == "UNVERIFIED" or row.get("verification_status") in ("UNVERIFIED", "pending_review") for row in rows)
    report["batches"][batch] = result
for kind, values in all_ids.items():
    seen = {}
    for value, batch in values: seen.setdefault(value, []).append(batch)
    duplicates = {value:batches for value,batches in seen.items() if len(batches)>1}
    report["duplicate_ids"][kind] = duplicates
    report["totals"][kind] = len(values)
for kind in ("main", "snapshot", "growth", "profession", "skill", "equipment"):
    report["totals"][kind] = sum(report["batches"][batch][kind] for batch in report["batches"])
for value in ("CLS-AGENT", "CLS-JIXIE-XUETU"):
    report["profession_conflicts"].append(value)
for kind in ("skill", "equipment"):
    structures = {}
    for batch, folder in folders.items():
        key = names[batch][kind]
        rows = [json.loads(line) for line in (folder / key).read_text(encoding="utf-8").splitlines() if line.strip()]
        structures[batch] = sorted(set().union(*(row.keys() for row in rows)))
    if structures["001-050"] != structures["051-100"]:
        report["field_structure_differences"][kind] = {"status":"manual_review", "batches":structures}
for batch, folder in folders.items():
    for filename in ("pilot_v2_unverified.md", "unverified_051-100.md"):
        path = folder / filename
        if path.is_file(): report["manual_review"].append({"batch":batch,"file":filename})
print(json.dumps(report, ensure_ascii=False, indent=2))

