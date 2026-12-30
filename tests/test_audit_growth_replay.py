import json, sqlite3, subprocess, sys, tempfile, unittest
from contextlib import closing
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
def run(rows):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'hms.db'
        with closing(sqlite3.connect(path)) as conn:
            conn.execute('CREATE TABLE growth_events(id TEXT, character_id TEXT, chapter INT, revision INT, kind TEXT, source_id TEXT, evidence TEXT, before_json TEXT, after_json TEXT)')
            conn.executemany('INSERT INTO growth_events VALUES(?,?,?,?,?,?,?,?,?)', rows)
            conn.commit()
        return subprocess.run([sys.executable, str(ROOT/'tools/audit_growth_replay.py'), str(path)], capture_output=True, text=True)
class ReplayAuditTests(unittest.TestCase):
    def test_missing_domain_is_unknown_and_pending(self):
        proc = run([('a','hero',1,1,'manual','s','e','{}','{}')]); report=json.loads(proc.stdout)
        self.assertEqual(proc.returncode,2); self.assertIn('state_domain_unknown',{x['code'] for x in report['findings']})
        self.assertEqual(report['findings'][0]['locator']['chapter'],1)
    def test_same_domain_chain_break_is_deterministic_failure(self):
        proc=run([('a','hero',1,1,'manual','s','e','{"_state_domain":"attributes","x":1}','{"_state_domain":"attributes","x":2}'),('b','hero',2,2,'manual','s','e','{"_state_domain":"attributes","x":4}','{"_state_domain":"attributes","x":5}')]); report=json.loads(proc.stdout)
        self.assertEqual(proc.returncode,3); self.assertIn('event_chain_break',{x['code'] for x in report['findings']})
    def test_different_domains_are_blocked(self):
        proc=run([('a','hero',1,1,'manual','s','e','{"_state_domain":"attributes","x":1}','{"_state_domain":"attributes","x":2}'),('b','hero',2,2,'manual','s','e','{"_state_domain":"race","x":2}','{"_state_domain":"race","x":3}')]); report=json.loads(proc.stdout)
        self.assertEqual(proc.returncode,2); self.assertIn('state_comparison_blocked',{x['code'] for x in report['findings']}); self.assertNotIn('event_chain_break',{x['code'] for x in report['findings']})
    def test_bad_json_is_deterministic_failure(self):
        proc=run([('a','hero',1,1,'manual','s','e','{','{}')]); self.assertEqual(proc.returncode,3); self.assertIn('invalid_event_json',{x['code'] for x in json.loads(proc.stdout)['findings']})
    def test_reverse_chapter_order_is_failure_and_located(self):
        proc=run([('a','hero',3,1,'manual','s','e','{"_state_domain":"attributes"}','{"_state_domain":"attributes"}'),('b','hero',2,2,'manual','s','e','{"_state_domain":"attributes"}','{"_state_domain":"attributes"}')]); report=json.loads(proc.stdout)
        reverse=next(item for item in report['findings'] if item['code']=='event_reverse_order')
        self.assertEqual(proc.returncode,3); self.assertEqual(reverse['event_id'],'b'); self.assertEqual(reverse['locator']['revision'],2)

