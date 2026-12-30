"""Read-only audit of character snapshots, growth events, and possession links."""
import argparse, json, sqlite3
from pathlib import Path
from contextlib import closing

def audit(path):
    findings=[]
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro", uri=True)) as db:
        db.row_factory=sqlite3.Row
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        def rows(table): return [dict(r) for r in db.execute(f"SELECT * FROM {table}")] if table in tables else []
        entities={r['id']:r for r in rows('entities')}; profiles={r['entity_id']:r for r in rows('character_profiles')}
        characters={k for k,v in entities.items() if v.get('entity_type')=='character'}
        for eid in characters-profiles.keys(): findings.append({'code':'character_profile_missing','character_id':eid,'status':'needs_review'})
        for eid in profiles.keys()-characters: findings.append({'code':'orphan_character_profile','character_id':eid,'status':'needs_review'})
        snapshots=rows('character_snapshots'); events=rows('growth_events')
        for eid in characters:
            ordered=sorted((s for s in snapshots if s['character_id']==eid),key=lambda x:(x['chapter'],x['created_at'],x['id']))
            if [s['id'] for s in ordered] != [s['id'] for s in [*ordered]]: findings.append({'code':'snapshot_order_invalid','character_id':eid,'status':'needs_review'})
            rev=[e['revision'] for e in sorted((e for e in events if e['character_id']==eid),key=lambda x:x['revision'])]
            if rev != list(range(1,len(rev)+1)): findings.append({'code':'event_revision_gap','character_id':eid,'status':'needs_review'})
        for e in events:
            if not e.get('source_id') or not e.get('evidence'): findings.append({'code':'growth_event_evidence_missing','event_id':e['id'],'status':'pending_review'})
            for field in ('before_json','after_json'):
                try: json.loads(e[field])
                except (TypeError,json.JSONDecodeError): findings.append({'code':'growth_event_state_invalid','event_id':e['id'],'field':field,'status':'needs_review'})
        source_ids={r['id'] for r in rows('source_references')}
        for s in snapshots:
            if s.get('source_id') and s['source_id'] not in source_ids: findings.append({'code':'snapshot_source_orphan','snapshot_id':s['id'],'status':'needs_review'})
        for table,definition in [('character_skill_instances','skills'),('character_equipment_instances','equipment')]:
            for row in rows(table):
                if row['character_id'] not in characters: findings.append({'code':'instance_character_orphan','table':table,'instance_id':row['id'],'status':'needs_review'})
                if row['definition_id'] not in {x['entity_id'] for x in rows(definition)}: findings.append({'code':'instance_definition_orphan','table':table,'instance_id':row['id'],'status':'needs_review'})
                if not row.get('source_id'): findings.append({'code':'instance_evidence_missing','table':table,'instance_id':row['id'],'status':'pending_review'})
        return {'database':str(Path(path).resolve()),'schema_version':db.execute('PRAGMA user_version').fetchone()[0],'findings':findings,'summary':{'finding_count':len(findings)},'integrity_check':db.execute('PRAGMA integrity_check').fetchone()[0],'foreign_key_violations':len(db.execute('PRAGMA foreign_key_check').fetchall())}
def main():
    parser=argparse.ArgumentParser(); parser.add_argument('database',type=Path); args=parser.parse_args(); print(json.dumps(audit(args.database),ensure_ascii=False,indent=2))
if __name__=='__main__': main()
