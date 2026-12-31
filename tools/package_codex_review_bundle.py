"""Create a safe, reproducible Codex review bundle. Default mode is manifest-only."""
import argparse,hashlib,json,subprocess,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
EXCLUDE_PARTS={'.git','.venv','node_modules','data','HMS-Temp-Data','canon-index','Raw','.aws','__pycache__'}
def allowed(path):
 rel=path.relative_to(ROOT); return not any(part in EXCLUDE_PARTS for part in rel.parts) and path.suffix.lower() not in {'.db','.sqlite','.sqlite3'}
def files():
 selected=[]
 for p in ROOT.rglob('*'):
  if p.is_file() and allowed(p): selected.append(p)
 return sorted(selected)
def manifest():
 result=[]
 for p in files():
  result.append({'path':str(p.relative_to(ROOT)).replace('\\','/'),'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'size':p.stat().st_size})
 return {'root':str(ROOT),'files':result,'git':{'branch':subprocess.check_output(['git','-C',str(ROOT),'branch','--show-current'],text=True).strip(),'head':subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip(),'status':subprocess.check_output(['git','-C',str(ROOT),'status','--short'],text=True).splitlines()}}
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--output',type=Path);ap.add_argument('--manifest',type=Path);ap.add_argument('--include',action='append',default=[]);a=ap.parse_args(); data=manifest()
 allowed_extra=[]
 temp_root=(ROOT.parent/'HMS-Temp-Data').resolve()
 for item in a.include:
  p=Path(item).resolve()
  if not p.is_file() or temp_root not in p.parents or p.suffix.lower() not in ('.json','.txt','.log','.sha256') or p.suffix.lower() in ('.db','.sqlite','.sqlite3'): raise SystemExit('include must be one explicit JSON/log/SHA256 file under HMS-Temp-Data')
  allowed_extra.append(p)
 for p in allowed_extra: data['files'].append({'path':'HMS-Temp-Data/'+p.name,'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'size':p.stat().st_size,'explicit_temp_artifact':True})
 if a.manifest: a.manifest.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
 if not a.output: print(json.dumps(data,ensure_ascii=False,indent=2)); return 0
 out=a.output.resolve(); allowed_root=(ROOT.parent/'HMS-Temp-Data').resolve()
 if allowed_root not in out.parents: raise SystemExit('output must be under HMS-Temp-Data')
 out.parent.mkdir(parents=True,exist_ok=True)
 with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
  for item in data['files']: z.write(ROOT/item['path'],'HMS-review/'+item['path'])
  z.writestr('HMS-review/manifest.json',json.dumps(data,ensure_ascii=False,indent=2))
 print(json.dumps({'output':str(out),'sha256':hashlib.sha256(out.read_bytes()).hexdigest(),'files':len(data['files'])},ensure_ascii=False)); return 0
if __name__=='__main__':raise SystemExit(main())
