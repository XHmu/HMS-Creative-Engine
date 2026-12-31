"""Map canon assets into Schema 9 staging tables in a disposable DB."""
import argparse, hashlib, json, sqlite3, zipfile
from datetime import datetime, timezone
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
KINDS = {'raw_record','fact_observation','source_evidence','entity_candidate','growth_event','ability_candidate','item_candidate','character_snapshot','profession_candidate','acquisition_candidate','ability_instance_candidate','item_instance_candidate','mechanism_observation','review_issue','conflict','processing_queue','legacy_ability_evidence','legacy_item_evidence','legacy_item_projection','legacy_skill_projection'}
def preview(asset_zip, output):
    output = Path(output).resolve()
    if output.exists(): raise FileExistsError(output)
    try:
        rows=[]
        with zipfile.ZipFile(asset_zip) as archive:
            for name in sorted(n for n in archive.namelist() if n.endswith('.jsonl') and '/data/' in n):
                for line_no,line in enumerate(archive.read(name).decode('utf8').splitlines(),1):
                    if not line.strip(): continue
                    row=json.loads(line); payload=row.get('payload')
                    if not isinstance(payload,dict): raise ValueError(f'{name}:{line_no} payload must be an object')
                    aid=row.get('asset_id'); kind=row.get('kind') or name.split('/data/')[1].split('.')[0]
                    if not isinstance(aid,str) or not aid: raise ValueError(f'{name}:{line_no} asset_id missing')
                    raw=json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode(); locator=row.get('locator') if isinstance(row.get('locator'),dict) else {}
                    row_sha=locator.get('row_sha256') if isinstance(locator.get('row_sha256'),str) else hashlib.sha256(raw).hexdigest()
                    rows.append((aid,row.get('unit') or 'unknown',kind,row.get('local_id'),row.get('chapters') if isinstance(row.get('chapters'),list) else [],row.get('source_refs') if isinstance(row.get('source_refs'),list) else [],row.get('reference_candidates') if isinstance(row.get('reference_candidates'),list) else [],locator,payload,row_sha))
        with sqlite3.connect(output) as db:
            db.execute('PRAGMA foreign_keys=ON'); db.executescript((ROOT/'backend/schema.sql').read_text(encoding='utf8'))
            with zipfile.ZipFile(ROOT.parent/'Assets'/'重要资源'/'HMS-SCHEMA-002.zip') as contract: db.executescript(contract.read('HMS-SCHEMA-002/staging_schema.sql').decode('utf8'))
            package=hashlib.sha256(Path(asset_zip).read_bytes()).hexdigest(); now=datetime.now(timezone.utc).isoformat()
            db.execute('INSERT INTO staging_packages VALUES(?,?,?,?,?,?)',(package,Path(asset_zip).name,'HMS-CANON-ASSETS-001',package,len(rows),now))
            for aid,unit,kind,local_id,chapters,refs,candidates,locator,payload,row_sha in rows:
                db.execute('INSERT INTO staging_assets VALUES(?,?,?,?,?,?,?,?,?,?,?)',(aid,package,unit,kind,local_id,json.dumps(chapters,ensure_ascii=False),json.dumps(refs,ensure_ascii=False),json.dumps(candidates,ensure_ascii=False),json.dumps(locator,ensure_ascii=False),json.dumps(payload,ensure_ascii=False),row_sha))
                db.execute('INSERT INTO staging_asset_revisions VALUES(?,?,?,?,?,?,?)',(aid,1,json.dumps(payload,ensure_ascii=False),'unreviewed','001 asset preview','codex',now))
            db.execute('PRAGMA user_version=9'); db.commit()
            duplicates=db.execute('SELECT kind,local_id,count(*) FROM staging_assets GROUP BY kind,local_id HAVING count(*)>1').fetchall()
            unknown=db.execute('SELECT count(*) FROM staging_assets WHERE kind NOT IN (%s)' % ','.join('?'*len(KINDS)),tuple(KINDS)).fetchone()[0]
            return {'database':str(output),'schema_version':9,'records':len(rows),'duplicate_groups':len(duplicates),'unknown_kinds':unknown,'integrity_check':db.execute('PRAGMA integrity_check').fetchone()[0],'foreign_key_violations':len(db.execute('PRAGMA foreign_key_check').fetchall())}
    except Exception:
        output.unlink(missing_ok=True); raise
if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('asset_zip',type=Path); parser.add_argument('output',type=Path)
    print(json.dumps(preview(**vars(parser.parse_args())),ensure_ascii=False,indent=2))