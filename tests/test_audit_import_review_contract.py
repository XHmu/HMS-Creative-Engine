import json,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class ImportContractTests(unittest.TestCase):
 def test_duplicate_and_missing_evidence(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'review.json'; p.write_text(json.dumps([{'record_id':'x','entity_kind':'skill'},{'record_id':'x','entity_kind':'equipment','detail':{'quality':'灰'}}]),encoding='utf8')
   report=json.loads(subprocess.check_output([sys.executable,str(ROOT/'tools/audit_import_review_contract.py'),str(p)],text=True))
   codes={x['code'] for x in report['findings']}; self.assertIn('duplicate_id',codes); self.assertIn('evidence_missing',codes); self.assertIn('quality_raw_missing',codes)
