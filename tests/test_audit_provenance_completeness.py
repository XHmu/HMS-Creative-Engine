import json,sqlite3,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class ProvenanceAuditTests(unittest.TestCase):
 def test_missing_source_and_unknown_evidence_are_reported(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'hms.db';c=sqlite3.connect(p);c.executescript('CREATE TABLE entities(id TEXT,source_type TEXT,canon_status TEXT); CREATE TABLE source_references(id TEXT); CREATE TABLE entity_sources(entity_id TEXT,source_id TEXT,evidence_type TEXT,confidence REAL); CREATE TABLE field_provenance(entity_id TEXT,field_path TEXT,source_id TEXT); PRAGMA user_version=8;');c.execute("INSERT INTO entities VALUES ('x','canon','proposed')");c.execute("INSERT INTO entity_sources VALUES ('x','s','mystery',NULL)");c.commit();c.close()
   report=json.loads(subprocess.check_output([sys.executable,str(ROOT/'tools/audit_provenance_completeness.py'),str(p)],text=True));codes={x['code'] for x in report['findings']}
   self.assertIn('canon_review_pending',codes);self.assertIn('evidence_type_unknown',codes);self.assertIn('confidence_not_provided',codes)
