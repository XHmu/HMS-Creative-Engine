import json,sqlite3,subprocess,sys,tempfile,unittest
from contextlib import closing
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class StagingPreviewTests(unittest.TestCase):
 def test_counts_duplicates_and_integrity_without_writing(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'staging.db'
   with closing(sqlite3.connect(p)) as c:
    c.executescript('CREATE TABLE staging_assets(asset_id TEXT,kind TEXT,local_id TEXT,unit TEXT,row_sha256 TEXT); CREATE TABLE staging_asset_revisions(asset_id TEXT,revision INT,disposition TEXT,reason TEXT); PRAGMA user_version=9;')
    c.executemany('INSERT INTO staging_assets VALUES(?,?,?,?,?)',[('a','ability_candidate','x','u','a'),('b','ability_candidate','x','u','b')]);c.execute("INSERT INTO staging_asset_revisions VALUES ('a',1,'unreviewed','pending')");c.execute("INSERT INTO staging_asset_revisions VALUES ('b',1,'needs_review','duplicate')");c.commit()
   before=p.read_bytes();proc=subprocess.run([sys.executable,str(ROOT/'tools/audit_schema002_staging.py'),str(p)],capture_output=True,text=True);report=json.loads(proc.stdout)
   self.assertEqual(proc.returncode,2);self.assertEqual(report['asset_count'],2);self.assertEqual(len(report['duplicate_groups']),1);self.assertEqual(before,p.read_bytes())
