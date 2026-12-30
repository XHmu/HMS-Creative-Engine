import json,subprocess,sys,tempfile,unittest,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class CanonSchemaPreviewTests(unittest.TestCase):
 def test_preview_creates_disposable_schema9_staging_db(self):
  with tempfile.TemporaryDirectory() as d:
   out=Path(d)/'preview.db'; asset=ROOT.parent/'Assets'/'重要资源'/'HMS-CANON-ASSETS-001.zip'
   proc=subprocess.run([sys.executable,str(ROOT/'tools/preview_canon_assets_schema002.py'),str(asset),str(out)],capture_output=True,text=True)
   self.assertEqual(proc.returncode,0,proc.stderr); report=json.loads(proc.stdout);self.assertEqual(report['schema_version'],9);self.assertEqual(report['records'],42606);self.assertEqual(report['integrity_check'],'ok');self.assertEqual(report['foreign_key_violations'],0)
