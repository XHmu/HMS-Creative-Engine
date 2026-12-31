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
 def test_state_reconstruction_orders_events_and_filters_removed_professions(self):
  self.c.post('/api/entities',json={'id':'job','name':'测试职业','entity_type':'profession'})
  attr=self.c.post('/api/mechanics/attributes',json={'key':'strength','name':'力量'}).json()
  plan={'revision':0,'stages':[{'stage_key':'root','name':'root','max_level':2,'growth':[{'level':level,'attribute_id':attr['id'],'amount':1} for level in (1,2)]}],'transitions':[]}
  self.assertEqual(self.c.put('/api/professions/job/mechanics',json=plan).status_code,200)
  state=self.c.get('/api/characters/hero/growth').json()
  def event(chapter,**fields):
   nonlocal state
   r=self.c.post('/api/characters/hero/growth',json={'chapter':chapter,'expected_growth_revision':state['revision'],'expected_epoch':state['epoch'],**fields})
   self.assertEqual(r.status_code,201,r.text);state=r.json();return state
  event(10,kind='profession_acquired',definition_id='job',role='main',stage_key='root')
  job=state['professions'][0]['id']
  event(11,kind='profession_level_up',instance_id=job)
  event(12,kind='profession_removed',instance_id=job)
  at10=self.c.get('/api/characters/hero/state?chapter=10').json();self.assertEqual(len(at10['professions']),1);self.assertTrue(at10['event_order_valid'])
  self.assertEqual(at10['professions'][0]['path'][0]['level'],1);self.assertTrue(at10['professions'][0]['active'])
  at11=self.c.get('/api/characters/hero/state?chapter=11').json();self.assertEqual(len(at11['professions']),1);self.assertTrue(at11['event_order_valid']);self.assertTrue(at11['reconstruction_complete']);self.assertEqual([e['revision'] for e in at11['events']],[2,1])
  self.assertEqual(at11['professions'][0]['path'][0]['level'],2);self.assertTrue(at11['professions'][0]['active'])
  at12=self.c.get('/api/characters/hero/state?chapter=12').json();self.assertEqual(at12['professions'],[]);self.assertTrue(at12['event_order_valid'])
