import json,os,shutil,subprocess,sys,tempfile,unittest,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; TOOL=ROOT/'tools/package_codex_review_bundle.py'
class BundleTests(unittest.TestCase):
 def test_manifest_and_output_path_protection(self):
  with tempfile.TemporaryDirectory() as d:
   manifest=Path(d)/'manifest.json'; out=Path(d)/'bundle.zip'
   report=json.loads(subprocess.check_output([sys.executable,str(TOOL),'--manifest',str(manifest)],text=True)); self.assertTrue(manifest.is_file()); self.assertIn('git',report); self.assertFalse(any('hms.db' in x['path'] for x in report['files']))
   self.assertFalse(any(x['path'].startswith('.git/') or '.venv/' in x['path'] or 'node_modules/' in x['path'] or x['path'].endswith(('.db-wal','.db-shm')) for x in report['files']))
   bad=subprocess.run([sys.executable,str(TOOL),'--output',str(out)],capture_output=True,text=True); self.assertNotEqual(bad.returncode,0)
 def test_explicit_json_artifact_allowed_but_database_rejected(self):
  with tempfile.TemporaryDirectory() as d:
   temp_root=ROOT.parent/'HMS-Temp-Data'; artifact=temp_root/'test-review-artifact.json'; artifact.write_text('{}',encoding='utf8')
   try:
    result=subprocess.run([sys.executable,str(TOOL),'--manifest',str(Path(d)/'m.json'),'--include',str(artifact)],capture_output=True,text=True); self.assertEqual(result.returncode,0)
    bad=temp_root/'test-review-artifact.db'; bad.write_bytes(b'x')
    result=subprocess.run([sys.executable,str(TOOL),'--manifest',str(Path(d)/'m2.json'),'--include',str(bad)],capture_output=True,text=True); self.assertNotEqual(result.returncode,0)
   finally:
    artifact.unlink(missing_ok=True); (temp_root/'test-review-artifact.db').unlink(missing_ok=True)
 def test_include_subdirectory_path_preserved(self):
  sub=ROOT.parent/'HMS-Temp-Data'/'r1-sub-test'; sub.mkdir(parents=True,exist_ok=True)
  f=sub/'nested.json'; f.write_text('{"k":"sub"}',encoding='utf8')
  try:
   with tempfile.TemporaryDirectory() as d:
    m=Path(d)/'m.json'
    r=subprocess.run([sys.executable,str(TOOL),'--manifest',str(m),'--include',str(f)],capture_output=True,text=True)
    self.assertEqual(r.returncode,0,r.stderr)
    paths=[x['path'] for x in json.loads(m.read_text(encoding='utf8'))['files']]
    self.assertIn('HMS-Temp-Data/r1-sub-test/nested.json',paths)
    out=ROOT.parent/'HMS-Temp-Data'/'r1-sub-test-bundle.zip'
    r2=subprocess.run([sys.executable,str(TOOL),'--output',str(out),'--include',str(f)],capture_output=True,text=True)
    self.assertEqual(r2.returncode,0,r2.stderr)
    with zipfile.ZipFile(out) as z:
     self.assertEqual(z.read('HMS-review/HMS-Temp-Data/r1-sub-test/nested.json'),b'{"k":"sub"}')
    out.unlink(missing_ok=True)
  finally:
   shutil.rmtree(sub,ignore_errors=True)
 def test_include_sensitive_directory_rejected(self):
  base=ROOT.parent/'HMS-Temp-Data'/'r1-sens-test'; cred=base/'credentials'; cred.mkdir(parents=True,exist_ok=True)
  f=cred/'secret.json'; f.write_text('{}',encoding='utf8')
  try:
   with tempfile.TemporaryDirectory() as d:
    r=subprocess.run([sys.executable,str(TOOL),'--manifest',str(Path(d)/'m.json'),'--include',str(f)],capture_output=True,text=True)
    self.assertNotEqual(r.returncode,0); self.assertIn('sensitive',r.stderr)
  finally:
   shutil.rmtree(base,ignore_errors=True)
 def test_include_outside_root_rejected(self):
  with tempfile.TemporaryDirectory() as d:
   outside=Path(d)/'outside.json'; outside.write_text('{}',encoding='utf8')
   r=subprocess.run([sys.executable,str(TOOL),'--manifest',str(Path(d)/'m.json'),'--include',str(outside)],capture_output=True,text=True)
   self.assertNotEqual(r.returncode,0)
 def test_include_symlink_escape_rejected(self):
  with tempfile.TemporaryDirectory() as d:
   target=Path(d)/'real.json'; target.write_text('{"secret":1}',encoding='utf8')
   link=ROOT.parent/'HMS-Temp-Data'/'r1-link-test.json'
   try:
    os.symlink(target,link)
   except (OSError,NotImplementedError):
    self.skipTest('symlink creation not permitted')
   try:
    r=subprocess.run([sys.executable,str(TOOL),'--manifest',str(Path(d)/'m.json'),'--include',str(link)],capture_output=True,text=True)
    self.assertNotEqual(r.returncode,0)
   finally:
    link.unlink(missing_ok=True)
 def test_bundle_rejects_git_history_with_forbidden_path(self):
  with tempfile.TemporaryDirectory() as d:
   d=Path(d); repo=d/'work'; repo.mkdir()
   def g(*a):
    r=subprocess.run(['git','-C',str(repo),*a],capture_output=True,text=True)
    if r.returncode!=0: raise AssertionError(f'git {a}: {r.stderr}')
    return r
   g('init','-q'); g('config','user.email','t@t'); g('config','user.name','t')
   (repo/'tools').mkdir(); shutil.copy2(TOOL, repo/'tools'/'package_codex_review_bundle.py')
   (repo/'README.md').write_text('init\n',encoding='utf8')
   g('add','README.md','tools/package_codex_review_bundle.py'); g('commit','-q','-m','init')
   base=g('rev-parse','HEAD').stdout.strip()
   g('checkout','-q','-b','feat')
   (repo/'data').mkdir(); (repo/'data'/'leak.txt').write_text('secret\n',encoding='utf8')
   g('add','data/leak.txt'); g('commit','-q','-m','add leak')
   g('rm','-q','data/leak.txt'); g('commit','-q','-m','remove leak')
   r=subprocess.run([sys.executable,str(repo/'tools'/'package_codex_review_bundle.py'),
     '--manifest',str(d/'m.json'),'--base',base],capture_output=True,text=True)
   self.assertNotEqual(r.returncode,0)
   self.assertIn('forbidden',r.stderr)
   m=d/'m.json'
   if m.is_file():
    txt=m.read_text(encoding='utf8')
    self.assertNotIn('data/leak.txt',txt)
    self.assertNotIn('secret',txt)
