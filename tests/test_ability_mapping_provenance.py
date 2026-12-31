import sqlite3,tempfile,unittest,json,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class ProvenanceAbilityTests(unittest.TestCase):
 def test_entity_sources_satisfy_evidence(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'db.sqlite'
   with sqlite3.connect(p) as c:
    c.executescript((ROOT/'backend/schema.sql').read_text(encoding='utf8'))
    c.execute("insert into entities values ('s','skill','x','','canon','proposed','active',1,'{}','x','x')")
    c.execute("insert into source_references(id,title) values ('src','source')")
    c.execute("insert into entity_sources(entity_id,source_id) values ('s','src')")
   c.close()
   r=subprocess.run([sys.executable,str(ROOT/'tools/audit_ability_equipment_mapping.py'),'--database',str(p)],capture_output=True,text=True)
   data=json.loads(r.stdout); self.assertFalse(any(x['code']=='evidence_missing' for x in data['findings']))
if __name__=='__main__':unittest.main()


