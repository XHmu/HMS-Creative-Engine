"""Map HMS-CANON-ASSETS-001 into Schema 002 staging tables in a disposable DB."""
import argparse,hashlib,json,sqlite3,zipfile
from datetime import datetime,timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
def preview(asset_zip, output):
 output=Path(output).resolve()
 if output.exists(): raise FileExistsError(output)
 with zipfile.ZipFile(asset_zip) as archive:
  names=[n for n in archive.namelist() if n.endswith('.jsonl') and '/data/' in n]
  rows=[]
  for name in names:
   for line_no,line in enumerate(archive.read(name).decode('utf8').splitlines(),1):
    if not line.strip(): continue
    payload=json.loads(line); raw=json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode()
    record_id=str(payload.get('record_id') or payload.get('id') or payload.get('data_id') or f'{name}:{line_no}')
    aid=hashlib.sha256(f'{name}:{line_no}:{record_id}'.encode()).hexdigest()
    rows.append((aid,name.split('/data/')[1].split('.')[0],record_id,payload,raw))
 with sqlite3.connect(output) as db:
  db.executescript((ROOT/'backend/schema.sql').read_text(encoding='utf8'))
  schema_zip=ROOT.parent/'Assets'/'重要资源'/'HMS-SCHEMA-002.zip'
  with zipfile.ZipFile(schema_zip) as contract: staging=contract.read('HMS-SCHEMA-002/staging_schema.sql').decode('utf8')
  db.executescript(staging); package=hashlib.sha256(Path(asset_zip).read_bytes()).hexdigest(); now=datetime.now(timezone.utc).isoformat()
  db.execute('INSERT INTO staging_packages VALUES(?,?,?,?,?,?)',(package,Path(asset_zip).name,'HMS-CANON-ASSETS-001',package,len(rows),now))
  for aid,kind,rid,payload,raw in rows:
   db.execute('INSERT INTO staging_assets(asset_id,package_sha256,unit,kind,local_id,chapters_json,source_refs_json,reference_candidates_json,locator_json,original_payload_json,row_sha256) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(aid,package,'all',kind,rid,'[]','[]','[]','{}',json.dumps(payload,ensure_ascii=False),hashlib.sha256(raw).hexdigest()))
   db.execute('INSERT INTO staging_asset_revisions VALUES(?,?,?,?,?,?,?)',(aid,1,json.dumps(payload,ensure_ascii=False),'unreviewed','001 asset preview','codex',now))
  db.commit(); db.execute('PRAGMA user_version=9')
  dup=db.execute('SELECT kind,local_id,count(*) FROM staging_assets GROUP BY kind,local_id HAVING count(*)>1').fetchall(); unknown=db.execute("SELECT count(*) FROM staging_assets WHERE kind NOT IN ('raw_record','fact_observation','source_evidence','entity_candidate','growth_event','ability_candidate','item_candidate','character_snapshot','profession_candidate','acquisition_candidate','ability_instance_candidate','item_instance_candidate','mechanism_observation','review_issue','conflict','processing_queue','legacy_ability_evidence','legacy_item_evidence','legacy_item_projection','legacy_skill_projection')").fetchone()[0]
  return {'database':str(output),'schema_version':9,'records':len(rows),'duplicate_groups':len(dup),'unknown_kinds':unknown,'integrity_check':db.execute('PRAGMA integrity_check').fetchone()[0],'foreign_key_violations':len(db.execute('PRAGMA foreign_key_check').fetchall())}
def main():
 p=argparse.ArgumentParser();p.add_argument('asset_zip',type=Path);p.add_argument('output',type=Path);a=p.parse_args();print(json.dumps(preview(a.asset_zip,a.output),ensure_ascii=False,indent=2))
if __name__=='__main__':main()
