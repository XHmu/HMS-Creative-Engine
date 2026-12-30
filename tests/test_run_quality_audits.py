import json,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; TOOL=ROOT/'tools/run_quality_audits.py'
class QualityRunnerTests(unittest.TestCase):
 def test_missing_input_fails(self):
  p=subprocess.run([sys.executable,str(TOOL),str(ROOT/'missing-quality-input')],capture_output=True,text=True)
  self.assertNotEqual(p.returncode,0); self.assertIn('temporary input not found',p.stderr+p.stdout)
 def test_formal_data_is_rejected(self):
  p=subprocess.run([sys.executable,str(TOOL),str(ROOT.parent/'data')],capture_output=True,text=True)
  self.assertNotEqual(p.returncode,0); self.assertIn('formal public data',p.stderr+p.stdout)
 def test_database_runs_replay_and_provenance_and_preserves_locators(self):
  import sqlite3
  from contextlib import closing
  with tempfile.TemporaryDirectory() as folder:
   db=Path(folder)/'test.db'
   with closing(sqlite3.connect(db)) as conn, conn:
    conn.executescript((ROOT/'backend/schema.sql').read_text(encoding='utf-8'))
    conn.execute("INSERT INTO entities(id,entity_type,name) VALUES ('hero','character','Hero')")
    conn.execute("INSERT INTO character_profiles(entity_id) VALUES ('hero')")
    conn.execute("""INSERT INTO growth_events VALUES
     ('e','hero',1,'manual_adjustment',2,NULL,NULL,'{}','{}','2026-01-01')""")
   before=db.read_bytes()
   proc=subprocess.run([sys.executable,str(TOOL),str(db)],capture_output=True,text=True)
   self.assertEqual(proc.returncode,2,proc.stderr)
   reports={r['tool']:r for r in json.loads(proc.stdout)['reports']}
   replay=reports['audit_growth_replay.py']
   provenance=reports['audit_provenance_completeness.py']
   self.assertEqual(replay['status'],'needs_review')
   self.assertEqual(replay['findings'][0]['event_id'],'e')
   self.assertEqual(provenance['findings'][0]['entity_id'],'hero')
   self.assertEqual(reports['audit_import_review_contract.py']['status'],'not_applicable')
   self.assertEqual(db.read_bytes(),before)
