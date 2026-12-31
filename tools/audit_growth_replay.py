import argparse,json,sqlite3
from contextlib import closing
from pathlib import Path
def audit(path):
 findings=[]
 with closing(sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True)) as db:
  db.row_factory=sqlite3.Row
  rows=[dict(r) for r in db.execute('SELECT * FROM growth_events ORDER BY character_id,revision,id')]
 grouped={}
 for row in rows: grouped.setdefault(row['character_id'],[]).append(row)
 for events in grouped.values():
  previous=None;last=None
  for row in events:
   locator={'character_id':row.get('character_id'),'chapter':row.get('chapter'),'revision':row.get('revision'),'event_id':row.get('id')}
   def finding(code,status,**extra):
    item={'code':code,'event_id':row.get('id'),'locator':locator,'status':status};item.update(extra);findings.append(item)
   key=(row['chapter'],row['revision'],row['id'])
   if last and key<last: finding('event_reverse_order','failed')
   last=key
   try: before,after=json.loads(row['before_json']),json.loads(row['after_json'])
   except (TypeError,json.JSONDecodeError): finding('invalid_event_json','failed');previous=None;continue
   if not row.get('source_id') or not row.get('evidence'): finding('missing_event_evidence','pending_review')
   bd=before.get('_state_domain') if isinstance(before,dict) else None;ad=after.get('_state_domain') if isinstance(after,dict) else None
   if not bd or not ad: finding('state_domain_unknown','unknown')
   elif bd!=ad: finding('state_domain_mismatch','blocked')
   elif previous is not None:
    prior,pd=previous;shared=(set(before)&set(prior))-{'_state_domain'}
    if pd!=bd or not shared: finding('state_comparison_blocked','blocked')
    elif any(before[k]!=prior[k] for k in shared): finding('event_chain_break','failed',state_domain=bd)
   previous=(after,ad)
 summary={'finding_count':len(findings),'failed':sum(x['status']=='failed' for x in findings),'blocked':sum(x['status']=='blocked' for x in findings),'unknown':sum(x['status']=='unknown' for x in findings),'pending_review':sum(x['status']=='pending_review' for x in findings)}
 return {'database':str(Path(path).resolve()),'read_only':True,'findings':findings,'summary':summary}
def main():
 p=argparse.ArgumentParser();p.add_argument('database');a=p.parse_args();r=audit(a.database);print(json.dumps(r,ensure_ascii=False,indent=2));return 3 if r['summary']['failed'] else 2 if r['findings'] else 0
if __name__=='__main__':raise SystemExit(main())

