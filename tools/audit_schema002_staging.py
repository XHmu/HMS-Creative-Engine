"""Read-only preview and conflict statistics for Schema 002 staging assets."""
import argparse,json,sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
def audit(path):
 with closing(sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True)) as db:
  db.row_factory=sqlite3.Row
  assets=[dict(r) for r in db.execute('SELECT asset_id,kind,local_id,unit,row_sha256 FROM staging_assets ORDER BY kind,local_id,asset_id')]
  revisions=[dict(r) for r in db.execute('SELECT asset_id,revision,disposition,reason FROM staging_asset_revisions')]
  dup={}
  for row in assets: dup.setdefault((row['kind'],row['local_id']),[]).append(row['asset_id'])
  duplicates=[{'kind':k[0],'local_id':k[1],'asset_ids':v} for k,v in dup.items() if len(v)>1]
  dispositions=Counter(row['disposition'] for row in revisions); kinds=Counter(row['kind'] for row in assets)
  integrity=db.execute('PRAGMA integrity_check').fetchone()[0]; foreign=len(db.execute('PRAGMA foreign_key_check').fetchall())
  return {'database':str(Path(path).resolve()),'read_only':True,'schema_version':db.execute('PRAGMA user_version').fetchone()[0],'asset_count':len(assets),'revision_count':len(revisions),'kind_counts':dict(kinds),'disposition_counts':dict(dispositions),'conflict_count':kinds.get('conflict',0),'review_issue_count':kinds.get('review_issue',0),'duplicate_groups':duplicates,'integrity_check':integrity,'foreign_key_violations':foreign}
def main():
 p=argparse.ArgumentParser();p.add_argument('database',type=Path);a=p.parse_args();r=audit(a.database);print(json.dumps(r,ensure_ascii=False,indent=2));raise SystemExit(3 if r['integrity_check']!='ok' or r['foreign_key_violations'] else 2 if r['duplicate_groups'] else 0)
if __name__=='__main__':main()
