"""Build a disposable Schema 9 temporary preview from canon assets."""
import argparse, hashlib, json, os, sqlite3, zipfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.services.lossless_json import loads as strict_json_loads
CONTRACT_ZIP = ROOT.parent / "Assets" / "重要资源" / "HMS-SCHEMA-002.zip"
ALLOWED_KINDS = {'raw_record','fact_observation','source_evidence','entity_candidate','growth_event','ability_candidate','item_candidate','character_snapshot','profession_candidate','acquisition_candidate','ability_instance_candidate','item_instance_candidate','mechanism_observation','review_issue','conflict','processing_queue','legacy_ability_evidence','legacy_item_evidence','legacy_item_projection','legacy_skill_projection'}

def contract_sql(name):
    with zipfile.ZipFile(CONTRACT_ZIP) as archive:
        member = next((item for item in archive.namelist() if item.endswith('/' + name)), None)
        if member is None:
            raise FileNotFoundError(f'Schema 002 contract file not found: {name}')
        return archive.read(member).decode('utf8')

def preview(asset_zip, output):
    output = Path(output).resolve()
    if output.exists() or output.is_symlink(): raise FileExistsError(output)
    with zipfile.ZipFile(asset_zip) as archive:
        rows = []
        for name in (n for n in archive.namelist() if n.endswith('.jsonl') and '/data/' in n):
            for line_no, line in enumerate(archive.read(name).decode('utf8').splitlines(), 1):
                if not line.strip(): continue
                payload = strict_json_loads(line); raw = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode()
                # CANON-ASSETS-001 already assigns the authoritative identity.
                # Never derive a replacement asset id from the archive position.
                asset_id = payload.get('asset_id')
                if not isinstance(asset_id, str) or not asset_id:
                    raise ValueError(f'{name}:{line_no} missing authoritative asset_id')
                kind = name.split('/data/')[1].split('.')[0]
                local_id = payload.get('local_id')
                rows.append((asset_id, payload.get('unit'), kind, local_id,
                             payload.get('chapters', []), payload.get('source_refs', []),
                             payload.get('reference_candidates', []), payload.get('locator', {}),
                             payload, raw, name, line_no))
    candidate = output.with_name(output.name + '.partial'); candidate.unlink(missing_ok=True)
    try:
        with closing(sqlite3.connect(candidate)) as db:
            db.execute('PRAGMA foreign_keys=ON'); db.executescript((ROOT / 'backend/schema.sql').read_text(encoding='utf8'))
            for contract in ('schema_extension.sql', 'seed_contract.sql', 'staging_schema.sql'): db.executescript(contract_sql(contract))
            package = hashlib.sha256(Path(asset_zip).read_bytes()).hexdigest(); now = datetime.now(timezone.utc).isoformat()
            db.execute('INSERT INTO staging_packages VALUES(?,?,?,?,?,?)', (package, Path(asset_zip).name, 'HMS-CANON-ASSETS-001', package, len(rows), now))
            for aid, unit, kind, local_id, chapters, source_refs, candidates, locator, payload, raw, name, line_no in rows:
                encoded = json.dumps(payload, ensure_ascii=False)
                db.execute('INSERT INTO staging_assets(asset_id,package_sha256,unit,kind,local_id,chapters_json,source_refs_json,reference_candidates_json,locator_json,original_payload_json,row_sha256) VALUES(?,?,?,?,?,?,?,?,?,?,?)', (aid, package, unit, kind, local_id, json.dumps(chapters, ensure_ascii=False), json.dumps(source_refs, ensure_ascii=False), json.dumps(candidates, ensure_ascii=False), json.dumps(locator, ensure_ascii=False), encoded, hashlib.sha256(raw).hexdigest()))
                db.execute('INSERT INTO staging_asset_revisions VALUES(?,?,?,?,?,?,?)', (aid, 1, encoded, 'unreviewed', '001 asset preview', 'codex', now))
            db.execute('PRAGMA user_version=9'); db.commit()
            table_names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            if len(table_names) != 62: raise ValueError(f'Schema 9 temporary contract requires 62 tables, got {len(table_names)}')
            integrity = db.execute('PRAGMA integrity_check').fetchone()[0]; foreign_keys = db.execute('PRAGMA foreign_key_check').fetchall()
            if integrity != 'ok' or foreign_keys: raise ValueError('Schema 9 integrity validation failed')
            duplicate_groups = db.execute('SELECT kind,local_id,count(*) FROM staging_assets GROUP BY kind,local_id HAVING count(*)>1').fetchall()
            placeholders = ','.join('?' * len(ALLOWED_KINDS)); unknown_kinds = db.execute(f'SELECT count(*) FROM staging_assets WHERE kind NOT IN ({placeholders})', tuple(ALLOWED_KINDS)).fetchone()[0]
            db.close()
        with closing(sqlite3.connect(candidate)) as reopened:
            if reopened.execute('PRAGMA user_version').fetchone()[0] != 9: raise ValueError('Schema 9 version did not persist after reopen')
        os.replace(candidate, output)
        return {'database': str(output), 'schema_version': 9, 'table_count': 62, 'records': len(rows), 'duplicate_groups': len(duplicate_groups), 'unknown_kinds': unknown_kinds, 'integrity_check': integrity, 'foreign_key_violations': len(foreign_keys), 'identity_preserved': True, 'fields_preserved': ['asset_id','local_id','unit','chapters','source_refs','reference_candidates','locator','payload']}
    except Exception:
        candidate.unlink(missing_ok=True); raise

def main():
    parser = argparse.ArgumentParser(); parser.add_argument('asset_zip', type=Path); parser.add_argument('output', type=Path); args = parser.parse_args(); print(json.dumps(preview(args.asset_zip, args.output), ensure_ascii=False, indent=2))

if __name__ == '__main__': main()
