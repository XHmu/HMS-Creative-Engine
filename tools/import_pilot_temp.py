"""Import the supplied PILOT JSONL package into an isolated HMS data directory."""
import json, sqlite3, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parent / "Staging" / "batches" / "pilot-001-100" / "HMS-PILOT-001-100-完整数据交付包"
DATA = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT.parent / "Staging" / "batches" / "pilot-001-100" / "data"

def _reject_constant(value):
    raise ValueError(f"non-finite JSON number {value}")

def read(path):
    return [json.loads(line, parse_constant=_reject_constant) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

def json_object_or_list(value, field, record_id):
    if value is None:
        return {}
    if not isinstance(value, (dict, list)):
        raise ValueError(f"{record_id}: {field} must be an object or array, refusing silent replacement")
    return value

def integer_or_none(value):
    if value is None:
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    raise ValueError(f"expected integer, got {value!r}")

def chapter_or_none(value, record_id):
    if value is None:
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    raise ValueError(f"{record_id}: chapter must be an integer, got {value!r}")

def main():
    DATA.mkdir(parents=True, exist_ok=True)
    db = DATA / "hms.db"
    if db.exists(): db.unlink()
    c = sqlite3.connect(db)
    c.row_factory = sqlite3.Row
    c.executescript((ROOT / "backend" / "schema.sql").read_text(encoding="utf-8"))
    raw_output = DATA / "pilot_raw_records.jsonl"
    conflict_output = DATA / "pilot_conflicts.json"
    raw_output.unlink(missing_ok=True); conflict_output.unlink(missing_ok=True)
    conflicts = []
    batches = {
        "001-050": PACKAGE / "001-050" / "pilot_001-050_V2",
        "051-100": PACKAGE / "051-100" / "pilot_051-100",
    }
    source_ids = {}
    for batch, folder in batches.items():
        lo, hi = batch.split("-")
        for chapter in range(int(lo), int(hi) + 1):
            sid = f"pilot-source-{chapter:03d}"
            source_ids[chapter] = sid
            c.execute("INSERT INTO source_references(id,title,chapter_number,source_type,notes,created_at) VALUES(?,?,?,?,?,CURRENT_TIMESTAMP)", (sid, f"《超神机械师》第{chapter}章", chapter, "canon", f"PILOT {batch}"))
    def add_raw(batch, kind, rows, id_key):
        for index, row in enumerate(rows):
            rid = str(row.get(id_key) or row.get("record_id") or f"{kind}-{index+1}")
            with raw_output.open("a", encoding="utf-8") as f: f.write(json.dumps({"batch":batch,"kind":kind,"record_id":rid,"payload":row},ensure_ascii=False)+"\n")
    all_snapshots = {}
    profession_payloads = {}
    revisions = {}
    for batch, folder in batches.items():
        main = read(folder / ("pilot_v2_001-050.jsonl" if batch == "001-050" else "pilot_051-100.jsonl"))
        snaps = read(folder / ("character_snapshots.jsonl" if batch == "001-050" else "character_snapshots_051-100.jsonl"))
        events = read(folder / ("growth_events.jsonl" if batch == "001-050" else "growth_events_051-100.jsonl"))
        profs = read(folder / ("profession_paths.jsonl" if batch == "001-050" else "profession_paths_051-100.jsonl"))
        skills = read(folder / ("skills.jsonl" if batch == "001-050" else "skills_051-100.jsonl"))
        equipment = read(folder / ("equipment.jsonl" if batch == "001-050" else "equipment_051-100.jsonl"))
        for kind, rows, key in [("main",main,"record_id"),("snapshot",snaps,"snapshot_id"),("growth",events,"event_id"),("profession",profs,"profession_id"),("skill",skills,"skill_id"),("equipment",equipment,"equipment_id")]: add_raw(batch, kind, rows, key)
        for s in snaps:
            cid = s["character_id"]
            if cid not in all_snapshots:
                name = s.get("character_name") or cid
                c.execute("INSERT INTO entities(id,entity_type,name,description,source_type,canon_status,status,current_version,metadata) VALUES(?,?,?,?,?,?,?,?,?)", (cid,"character",name,"PILOT原著人物资料","canon","verified","active",1,json.dumps({"pilot":True},ensure_ascii=False)))
                c.execute("INSERT INTO character_profiles(entity_id,extra_data) VALUES(?,?)", (cid, json.dumps({"pilot_batches":[batch]},ensure_ascii=False)))
                all_snapshots[cid] = True
            c.execute("INSERT INTO character_snapshots(id,character_id,chapter,name,experience,free_attribute_points,potential_points,source_id,evidence,created_at) VALUES(?,?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)", (s["snapshot_id"],cid,s["chapter"],s.get("character_name") or cid,integer_or_none(s.get("experience")),integer_or_none(s.get("free_attribute_points")),integer_or_none(s.get("potential_points")),source_ids[s["chapter"]],s.get("evidence","")))
            confidence = s.get("confidence")
            if confidence is not None and (isinstance(confidence, bool) or not isinstance(confidence, (int, float))):
                raise ValueError(f"{s.get('snapshot_id')}: confidence must be numeric")
            c.execute("INSERT OR IGNORE INTO entity_sources(entity_id,source_id,evidence_type,confidence,notes) VALUES(?,?,?,?,?)", (cid,source_ids[s["chapter"]],"explicit",confidence,"PILOT snapshot"))
        for event in events:
            cid = event["character_id"]
            if cid not in all_snapshots:
                c.execute("INSERT OR IGNORE INTO entities(id,entity_type,name,description,source_type,canon_status,status,current_version,metadata) VALUES(?,?,?,?,?,?,?,?,?)", (cid,"character",cid,"PILOT原著人物资料","canon","verified","active",1,json.dumps({"pilot":True,"snapshot_missing":True},ensure_ascii=False)))
                c.execute("INSERT OR IGNORE INTO character_profiles(entity_id,extra_data) VALUES(?,?)", (cid, json.dumps({"pilot_batches":[batch]},ensure_ascii=False)))
                all_snapshots[cid] = True
            revisions[cid] = revisions.get(cid, 0) + 1
            c.execute("INSERT INTO growth_events(id,character_id,revision,kind,chapter,source_id,evidence,before_json,after_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)", (event["event_id"],cid,revisions[cid],"manual_adjustment",event["chapter"],source_ids[event["chapter"]],event.get("evidence",""),json.dumps(event.get("changes",{}),ensure_ascii=False),json.dumps(event,ensure_ascii=False)))
        for p in profs:
            original_pid = p["profession_id"]
            if original_pid in profession_payloads and profession_payloads[original_pid] != p:
                conflicts.append({"entity_id":original_pid,"batch_a":profession_payloads[original_pid][0],"payload_a":profession_payloads[original_pid][1],"batch_b":batch,"payload_b":p})
            profession_payloads.setdefault(original_pid, (batch, p))
            pid = p["profession_id"] if p["profession_id"] not in ("CLS-AGENT","CLS-JIXIE-XUETU") or batch == "001-050" else p["profession_id"] + "-051-100"
            c.execute("INSERT OR IGNORE INTO entities(id,entity_type,name,description,source_type,canon_status,status,current_version,metadata) VALUES(?,?,?,?,?,?,?,?,?)", (pid,"profession",p.get("profession_name",pid),"PILOT职业节点","canon","verified" if not p.get("is_placeholder") else "proposed","active",1,json.dumps({"pilot_batch":batch,"raw_id":p["profession_id"]},ensure_ascii=False)))
            rewards = json_object_or_list(p.get("growth_rewards"), "growth_rewards", original_pid)
            conditions = json_object_or_list(p.get("advancement_conditions"), "advancement_conditions", original_pid)
            c.execute("INSERT OR IGNORE INTO professions(entity_id,profession_category,parent_profession_id,base_attributes_json,growth_rules_json,special_traits_json,is_advanced) VALUES(?,?,?,?,?,?,?)", (pid,p.get("profession_branch"),None,json.dumps({},ensure_ascii=False),json.dumps(conditions,ensure_ascii=False),json.dumps({"raw":p,"growth_rewards":rewards},ensure_ascii=False),0))
            chapter = chapter_or_none(p.get("first_appearance_chapter"), original_pid)
            if isinstance(chapter, int) and chapter in source_ids:
                c.execute("INSERT OR IGNORE INTO entity_sources(entity_id,source_id,evidence_type,notes) VALUES(?,?,?,?)", (pid, source_ids[chapter], "explicit", f"PILOT {batch} profession node"))
        for kind, rows, prefix in [("skill",skills,"skill"),("equipment",equipment,"equipment")]:
            for i, x in enumerate(rows):
                eid = x.get("skill_id") or x.get("equipment_id") or f"{prefix}-{batch}-{i+1}"
                eid = f"{batch}-{eid}"
                name = x.get("skill_name") or x.get("equipment_name") or x.get("subject") or eid
                c.execute("INSERT INTO entities(id,entity_type,name,description,source_type,canon_status,status,current_version,metadata) VALUES(?,?,?,?,?,?,?,?,?)", (eid,"skill" if kind=="skill" else "equipment",name,"PILOT投影记录","canon","verified" if x.get("verification_status") in (None,"verified") else "proposed","active",1,json.dumps({"pilot_batch":batch,"projection":True},ensure_ascii=False)))
                table = "skills" if kind=="skill" else "equipment"
                c.execute(f"INSERT INTO {table}(entity_id) VALUES(?)", (eid,))
                chapter = x.get("chapter") if x.get("chapter") is not None else x.get("acquisition_chapter")
                chapter = chapter_or_none(chapter, eid)
                if isinstance(chapter, int) and chapter in source_ids:
                    c.execute("INSERT OR IGNORE INTO entity_sources(entity_id,source_id,evidence_type,notes) VALUES(?,?,?,?)", (eid, source_ids[chapter], "explicit", f"PILOT {batch} projection; raw record {x.get('record_id') or x.get('source_record_id') or eid}"))
        c.commit()
    for row in c.execute("SELECT id,entity_type,name,description,source_type,canon_status,status,current_version FROM entities").fetchall():
        c.execute("INSERT OR IGNORE INTO entity_versions(entity_id,version_number,snapshot_json,change_note,created_at) VALUES(?,?,?,?,CURRENT_TIMESTAMP)", (row[0],1,json.dumps(dict(row),ensure_ascii=False),"PILOT临时导入"))
    c.execute("PRAGMA user_version=8")
    c.commit(); c.close()
    conflict_output.write_text(json.dumps(conflicts,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"database":str(db),"characters":len(all_snapshots),"sources":100,"raw_records_file":str(raw_output),"conflicts":len(conflicts)},ensure_ascii=False))
if __name__ == "__main__": main()

