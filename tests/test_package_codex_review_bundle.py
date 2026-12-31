import json,subprocess,sys,tempfile,unittest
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
