"""Import the supplied PILOT JSONL package into an isolated HMS data directory."""
import json, os, shutil, sqlite3, sys, uuid
from contextlib import closing
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.services.lossless_json import loads as strict_json_loads
PACKAGE = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parent / "Staging" / "batches" / "pilot-001-100" / "HMS-PILOT-001-100-完整数据交付包"
DATA = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT.parent / "Staging" / "batches" / "pilot-001-100" / "data"

FORMAL_DB = Path(r"D:\Documents\HMS-Creative-Engine\data\hms.db").resolve()

def validate_target(data: Path) -> Path:
    data = data.resolve()
    if data == ROOT.resolve() or data == ROOT.parent.resolve():
        raise ValueError("refusing project root as import target")
    if data.name.lower() != "data" or data.parent.name.lower() not in {"pilot-001-100", "staging", "runtime", "devdata"}:
        raise ValueError(f"import target must be an isolated data directory: {data}")
    db = (data / "hms.db").resolve()
    if db == FORMAL_DB or (db.parent.name.lower() == "data" and db.parent.parent.name.lower() == "hms-creative-engine"):
        raise ValueError("formal database path is protected")
    for suffix in ("", "-wal", "-shm"):
        if Path(str(db) + suffix).exists() and suffix in ("-wal", "-shm"):
            raise ValueError("active target database WAL/SHM files require a quiescent database")
    return db

def read(path):
    return [strict_json_loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

def integer_or_none(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else None

def publish_files(candidate_db, target_db, raw_import, raw_final, conflict_import, conflict_final):
    """Publish files with best-effort rollback and retained recovery materials."""
    targets = ((target_db, candidate_db), (raw_final, raw_import), (conflict_final, conflict_import))
    backups = []
    replaced = []
    try:
        for target, _ in targets:
            # Never overwrite an unknown rollback artifact from an earlier run.
            backup = target.with_name(target.name + ".rollback")
            if backup.exists():
                backup = target.with_name(target.name + f".rollback.{uuid.uuid4().hex}")
            existed = target.exists()
            if existed:
                shutil.copy2(target, backup)
            backups.append((target, backup, existed))
        for target, source in targets:
            os.replace(source, target)
            replaced.append(target)
    except Exception as publish_error:
        restore_errors = []
        for target, backup, existed in reversed(backups):
            if target not in replaced:
                backup.unlink(missing_ok=True)
                continue
            try:
                if existed:
                    os.replace(backup, target)
                else:
                    target.unlink(missing_ok=True)
            except Exception as restore_error:
                restore_errors.append(f"{target}: {restore_error}")
        retained = [str(backup) for _, backup, _ in backups if backup.exists()]
        detail = f"publication failed: {publish_error}; rollback materials retained at {retained}"
        if restore_errors:
            detail += f"; restoration failures: {restore_errors}"
        error_type = RuntimeError if restore_errors else type(publish_error)
        raise error_type(detail) from publish_error
    else:
        for _, backup, _ in backups:
            backup.unlink(missing_ok=True)

def _main():
    db = validate_target(DATA)
    DATA.mkdir(parents=True, exist_ok=True)
    candidate = DATA / "hms.db.importing"
    if any(Path(str(candidate) + suffix).exists() for suffix in ("-wal", "-shm")):
        raise ValueError("stale candidate WAL/SHM files require manual cleanup")
    if candidate.exists():
        raise ValueError("candidate database already exists; refusing to overwrite it")
    # Keep the destination and disposable candidate distinct.  The destination
    # is replaced only after the candidate and all companion records validate.
    candidate_db = candidate
    c = sqlite3.connect(candidate_db)
    c.row_factory = sqlite3.Row
    c.executescript((ROOT / "backend" / "schema.sql").read_text(encoding="utf-8"))
    raw_output = DATA / "pilot_raw_records.jsonl.importing"
    conflict_output = DATA / "pilot_conflicts.json.importing"
    if raw_output.exists() or conflict_output.exists():
        raise ValueError("importing record artifact already exists; refusing to overwrite it")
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
    def safe_read(path):
        try:
            return read(path)
        except Exception:
            c.close()
            candidate.unlink(missing_ok=True)
            raw_output.unlink(missing_ok=True)
            conflict_output.unlink(missing_ok=True)
            raise

    def add_raw(batch, kind, rows, id_key):
        for index, row in enumerate(rows):
            rid = str(row.get(id_key) or row.get("record_id") or f"{kind}-{index+1}")
            with raw_output.open("a", encoding="utf-8") as f: f.write(json.dumps({"batch":batch,"kind":kind,"record_id":rid,"payload":row},ensure_ascii=False)+"\n")
    all_snapshots = {}
    profession_payloads = {}
    revisions = {}
    for batch, folder in batches.items():
        main = safe_read(folder / ("pilot_v2_001-050.jsonl" if batch == "001-050" else "pilot_051-100.jsonl"))
        snaps = safe_read(folder / ("character_snapshots.jsonl" if batch == "001-050" else "character_snapshots_051-100.jsonl"))
        events = safe_read(folder / ("growth_events.jsonl" if batch == "001-050" else "growth_events_051-100.jsonl"))
        profs = safe_read(folder / ("profession_paths.jsonl" if batch == "001-050" else "profession_paths_051-100.jsonl"))
        skills = safe_read(folder / ("skills.jsonl" if batch == "001-050" else "skills_051-100.jsonl"))
        equipment = safe_read(folder / ("equipment.jsonl" if batch == "001-050" else "equipment_051-100.jsonl"))
        for kind, rows, key in [("main",main,"record_id"),("snapshot",snaps,"snapshot_id"),("growth",events,"event_id"),("profession",profs,"profession_id"),("skill",skills,"skill_id"),("equipment",equipment,"equipment_id")]: add_raw(batch, kind, rows, key)
        for s in snaps:
            cid = s["character_id"]
            if cid not in all_snapshots:
                name = s.get("character_name") or cid
                c.execute("INSERT INTO entities(id,entity_type,name,description,source_type,canon_status,status,current_version,metadata) VALUES(?,?,?,?,?,?,?,?,?)", (cid,"character",name,"PILOT原著人物资料","canon","verified","active",1,json.dumps({"pilot":True},ensure_ascii=False)))
                c.execute("INSERT INTO character_profiles(entity_id,extra_data) VALUES(?,?)", (cid, json.dumps({"pilot_batches":[batch]},ensure_ascii=False)))
                all_snapshots[cid] = True
            c.execute("INSERT INTO character_snapshots(id,character_id,chapter,name,experience,free_attribute_points,potential_points,source_id,evidence,created_at) VALUES(?,?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)", (s["snapshot_id"],cid,s["chapter"],s.get("character_name") or cid,integer_or_none(s.get("experience")),integer_or_none(s.get("free_attribute_points")),integer_or_none(s.get("potential_points")),source_ids[s["chapter"]],s.get("evidence","")))
            confidence = s.get("confidence") if isinstance(s.get("confidence"),(int,float)) else None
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
            rewards = p.get("growth_rewards") if isinstance(p.get("growth_rewards"),(dict,list)) else {}
            conditions = p.get("advancement_conditions") if isinstance(p.get("advancement_conditions"),(dict,list)) else {}
            c.execute("INSERT OR IGNORE INTO professions(entity_id,profession_category,parent_profession_id,base_attributes_json,growth_rules_json,special_traits_json,is_advanced) VALUES(?,?,?,?,?,?,?)", (pid,p.get("profession_branch"),None,json.dumps({},ensure_ascii=False),json.dumps(conditions,ensure_ascii=False),json.dumps({"raw":p,"growth_rewards":rewards},ensure_ascii=False),0))
            chapter = p.get("first_appearance_chapter")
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
                chapter = x.get("chapter") or x.get("acquisition_chapter")
                if isinstance(chapter, int) and chapter in source_ids:
                    c.execute("INSERT OR IGNORE INTO entity_sources(entity_id,source_id,evidence_type,notes) VALUES(?,?,?,?)", (eid, source_ids[chapter], "explicit", f"PILOT {batch} projection; raw record {x.get('record_id') or x.get('source_record_id') or eid}"))
        c.commit()
    for row in c.execute("SELECT id,entity_type,name,description,source_type,canon_status,status,current_version FROM entities").fetchall():
        c.execute("INSERT OR IGNORE INTO entity_versions(entity_id,version_number,snapshot_json,change_note,created_at) VALUES(?,?,?,?,CURRENT_TIMESTAMP)", (row[0],1,json.dumps(dict(row),ensure_ascii=False),"PILOT临时导入"))
    c.execute("PRAGMA user_version=8")
    c.commit()
    if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or c.execute("PRAGMA foreign_key_check").fetchall():
        c.close(); candidate.unlink(missing_ok=True); raise RuntimeError("pilot import validation failed")
    c.close()
    conflict_output.write_text(json.dumps(conflicts,ensure_ascii=False,indent=2),encoding="utf-8")
    if db.exists():
        from backend.app.services.storage import make_backup
        make_backup(db, DATA / "backups", "pilot-pre-import")
    try:
        publish_files(candidate, db, raw_output, DATA / "pilot_raw_records.jsonl", conflict_output, DATA / "pilot_conflicts.json")
    except Exception:
        raise
    print(json.dumps({"database":str(db),"characters":len(all_snapshots),"sources":100,"raw_records_file":str(DATA / "pilot_raw_records.jsonl"),"conflicts":len(conflicts)},ensure_ascii=False))
def main():
    target_validated = False
    known_before = {}
    try:
        validate_target(DATA)
        target_validated = True
        for name in ("hms.db.importing", "pilot_raw_records.jsonl.importing", "pilot_conflicts.json.importing"):
            known_before[name] = (DATA.resolve() / name).exists()
        return _main()
    except Exception:
        # Build failures happen before the candidate connection is normally
        # closed.  Remove every importing artifact before surfacing the error.
        if target_validated:
            for name, existed in known_before.items():
                if not existed:
                    (DATA.resolve() / name).unlink(missing_ok=True)
        raise

if __name__ == "__main__": main()

