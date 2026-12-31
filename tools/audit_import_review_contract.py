"""Read-only audit of a PILOT import review package or JSON preview."""
import argparse, json
from pathlib import Path

def audit(records):
    findings=[]; ids={}
    for i,row in enumerate(records,1):
        rid=row.get('record_id') or row.get('id') or row.get('data_id')
        if rid: ids.setdefault(str(rid),[]).append(i)
        if not row.get('source') and not row.get('source_id') and not row.get('evidence'):
            findings.append({'index':i,'code':'evidence_missing','status':'pending_review'})
        if row.get('source_type')=='canon' and row.get('canon_status') in ('fanmade','fanon'):
            findings.append({'index':i,'code':'canon_fanmade_conflict','status':'needs_review'})
        if row.get('review_status') not in (None,'candidate','needs_review','approved','rejected','disputed'):
            findings.append({'index':i,'code':'review_status_invalid','status':'needs_review'})
        if row.get('entity_kind') in ('skill','equipment') and row.get('character_id') and not row.get('acquisition'):
            findings.append({'index':i,'code':'instance_without_acquisition_evidence','status':'needs_review'})
        detail=row.get('detail') if isinstance(row.get('detail'),dict) else row
        if 'quality' in detail and 'quality_raw' not in detail:
            findings.append({'index':i,'code':'quality_raw_missing','status':'pending_review'})
    for rid,positions in ids.items():
        if len(positions)>1: findings.append({'id':rid,'positions':positions,'code':'duplicate_id','status':'needs_review'})
    return {'records':len(records),'findings':findings,'summary':{'finding_count':len(findings),'duplicate_ids':sum(x['code']=='duplicate_id' for x in findings)},'policy':{'raw_preserved':True,'auto_overwrite':False,'unknown_status':'pending_review'}}

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('input',type=Path); args=ap.parse_args()
    p=args.input.resolve()
    if p.suffix.lower()=='.json': records=json.loads(p.read_text(encoding='utf8'))
    elif p.is_dir():
        records=[]
        for f in sorted(p.rglob('*.jsonl')):
            records.extend(json.loads(line) for line in f.read_text(encoding='utf8').splitlines() if line.strip())
    else: raise SystemExit('input must be temporary JSON or review package directory')
    print(json.dumps({'input':str(p),**audit(records)},ensure_ascii=False,indent=2))
if __name__=='__main__': main()
