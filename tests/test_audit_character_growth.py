import sqlite3, subprocess, sys, tempfile, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class CharacterAuditTests(unittest.TestCase):
 def test_reports_missing_evidence_without_writing(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'hms.db'
   c=sqlite3.connect(p)
   c.executescript('CREATE TABLE entities(id TEXT,entity_type TEXT); CREATE TABLE character_profiles(entity_id TEXT); CREATE TABLE character_snapshots(id TEXT,character_id TEXT,chapter INTEGER,created_at TEXT,source_id TEXT); CREATE TABLE growth_events(id TEXT,character_id TEXT,revision INTEGER,source_id TEXT,evidence TEXT,before_json TEXT,after_json TEXT); CREATE TABLE source_references(id TEXT); CREATE TABLE character_skill_instances(id TEXT,character_id TEXT,definition_id TEXT,source_id TEXT); CREATE TABLE skills(entity_id TEXT); PRAGMA user_version=8;')
   c.execute("INSERT INTO entities VALUES ('hero','character')"); c.execute("INSERT INTO character_profiles VALUES ('hero')"); c.execute("INSERT INTO growth_events VALUES ('e','hero',1,NULL,NULL,'{}','{}')"); c.commit(); c.close()
   before=p.read_bytes(); out=subprocess.check_output([sys.executable,str(ROOT/'tools/audit_character_growth.py'),str(p)],text=True); report=__import__('json').loads(out)
   self.assertTrue(any(x['code']=='growth_event_evidence_missing' for x in report['findings'])); self.assertEqual(before,p.read_bytes())
