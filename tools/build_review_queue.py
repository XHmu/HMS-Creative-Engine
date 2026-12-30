"""Build a prioritized read-only review queue from audit JSON reports."""
import argparse,json
from pathlib import Path
ORDER={'failed':0,'blocker':0,'missing':1,'pending_review':2,'unknown':3,'not_provided':4}
def main():
 ap=argparse.ArgumentParser();ap.add_argument('reports',nargs='+',type=Path);ap.add_argument('--output',type=Path);a=ap.parse_args();items=[]
 for report in a.reports:
  data=json.loads(report.read_text(encoding='utf8'))
  for finding in data.get('findings',[]):
   status=finding.get('status','unknown'); item=dict(finding);item['audit_report']=str(report.resolve());item['priority']=ORDER.get(status,3);item['category']='blocker' if status in ('failed','blocker') else ('evidence_missing' if status=='missing' else status);items.append(item)
 queue={'read_only':True,'source_reports':[str(x.resolve()) for x in a.reports],'total':len(items),'items':sorted(items,key=lambda x:(x['priority'],x.get('code',''),str(x.get('entity_id',x.get('event_id',x.get('index',''))))))}
 text=json.dumps(queue,ensure_ascii=False,indent=2)
 if a.output:a.output.write_text(text,encoding='utf8')
 else:print(text)
 return 0
if __name__=='__main__':raise SystemExit(main())
