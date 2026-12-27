import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend.app import main
from backend.app.services import storage
class GrowthBatchTests(unittest.TestCase):
 def setUp(self):
  d=Path(self.enterContext(tempfile.TemporaryDirectory()));db=d/'hms.db';self.enterContext(patch.multiple(main,DATA=d,DB=db,BACKUPS=d/'backups',DATA_MODE='custom',connect=lambda:storage.connect(db)));self.c=self.enterContext(TestClient(main.app));self.c.post('/api/entities',json={'id':'hero','name':'人物','entity_type':'character'})
 def test_order_source_state_and_conflict(self):
  records=[{'character_id':'hero','kind':'manual_adjustment','chapter':10,'before':{'x':1},'after':{'x':2},'evidence':'原著事件'},{'character_id':'hero','kind':'manual_adjustment','chapter':12,'before':{'x':2},'after':{'x':3},'evidence':'后续事件'}];self.assertEqual(self.c.post('/api/growth-events/batch',json={'format':'json','content':json.dumps(records),'commit':True}).json()['committed'],True);historical=self.c.get('/api/characters/hero/state?chapter=11').json();self.assertEqual([e['chapter'] for e in historical['events']],[10]);self.assertTrue(historical['event_order_valid']);self.assertEqual(historical['calculation_trace']['event_count'],1);self.assertEqual(self.c.post('/api/growth-events/batch',json={'format':'json','content':json.dumps([{'character_id':'missing','kind':'manual_adjustment','chapter':20,'before':{'x':1},'after':{'x':2}}]),'commit':True}).json()['committed'],False)
