"""Read-only audit of entity and field provenance completeness."""
import argparse,json,sqlite3
from pathlib import Path
from contextlib import closing
def audit(path):
 findings=[]
 with closing(sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro", uri=True)) as db:
  db.row_factory=sqlite3.Row
  tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
  def rows(t): return [dict(r) for r in db.execute(f'SELECT * FROM {t}')] if t in tables else []
  sources={r['id']:r for r in rows('source_references')}; links=rows('entity_sources'); fields=rows('field_provenance')
  linked={r['entity_id'] for r in links}
  for e in rows('entities'):
   if e['id'] not in linked: findings.append({'code':'entity_source_missing','entity_id':e['id'],'status':'missing'})
   if e.get('source_type')=='canon' and e.get('canon_status') in ('proposed','unknown'): findings.append({'code':'canon_review_pending','entity_id':e['id'],'status':'pending_review'})
  for l in links:
   if l['source_id'] not in sources: findings.append({'code':'source_reference_orphan','entity_id':l['entity_id'],'status':'failed'})
   if l.get('evidence_type') not in ('explicit','inferred','supplement','derived'): findings.append({'code':'evidence_type_unknown','entity_id':l['entity_id'],'status':'unknown'})
   if l.get('confidence') is None: findings.append({'code':'confidence_not_provided','entity_id':l['entity_id'],'status':'not_provided'})
  for f in fields:
   if f['source_id'] not in sources: findings.append({'code':'field_source_orphan','entity_id':f['entity_id'],'status':'failed'})
   if not f.get('field_path'): findings.append({'code':'field_path_missing','entity_id':f['entity_id'],'status':'missing'})
  return {'database':str(Path(path).resolve()),'read_only':True,'findings':findings,'summary':{'finding_count':len(findings),'missing':sum(x['status']=='missing' for x in findings),'unknown':sum(x['status']=='unknown' for x in findings),'not_provided':sum(x['status']=='not_provided' for x in findings),'pending_review':sum(x['status']=='pending_review' for x in findings)},'integrity_check':db.execute('PRAGMA integrity_check').fetchone()[0],'foreign_key_violations':len(db.execute('PRAGMA foreign_key_check').fetchall())}
def main():
 ap=argparse.ArgumentParser();ap.add_argument('database',type=Path);args=ap.parse_args();print(json.dumps(audit(args.database),ensure_ascii=False,indent=2))
if __name__=='__main__':main()
