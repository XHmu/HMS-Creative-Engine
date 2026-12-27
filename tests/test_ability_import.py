import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend.app import main
from backend.app.services import storage
class AbilityImportTests(unittest.TestCase):
 def setUp(self):
  d=Path(self.enterContext(tempfile.TemporaryDirectory()));db=d/'hms.db'
  self.enterContext(patch.multiple(main,DATA=d,DB=db,BACKUPS=d/'backups',DATA_MODE='custom',connect=lambda:storage.connect(db)))
  self.c=self.enterContext(TestClient(main.app))
  self.c.post('/api/entities',json={'id':'hero','name':'人物','entity_type':'character'})
 def post(self,records,commit=False):
  r=self.c.post('/api/abilities/batch',json={'format':'json','content':json.dumps(records),'commit':commit})
  self.assertEqual(r.status_code,200,r.text);return r.json()
 def test_preview_conflict_commit_and_acquisition(self):
  rec={'id':'gunner_skill','name':'枪炮技能','kind':'skill','detail':{'skill_category':'skill'},'acquisition':{'character_id':'hero','chapter':12,'method':'任务奖励','lifecycle':'temporary','expires_chapter':20}}
  self.assertEqual(self.post([rec])['counts']['new'],1)
  self.assertEqual(self.c.get('/api/entities/gunner_skill').status_code,404)
  self.assertTrue(self.post([rec],True)['committed'])
  state=self.c.get('/api/characters/hero/growth').json()
  self.assertEqual(state['skills'][0]['definition_id'],'gunner_skill')
  self.assertIn('任务奖励', state['events'][0]['evidence'])
  self.assertIn('生命周期：temporary', state['events'][0]['evidence'])
  historical=self.c.get('/api/characters/hero/state?chapter=11').json()
  self.assertFalse(historical['skills'])
  current=self.c.get('/api/characters/hero/state?chapter=12').json()
  self.assertEqual(current['skills'][0]['definition_id'],'gunner_skill')
  self.assertEqual(self.post([rec],True)['counts']['duplicate'],1)
  bad=dict(rec);bad['name']='冲突'
  self.assertFalse(self.post([bad],True)['committed'])
 def test_csv_and_perk_equipment(self):
  csv='id,name,kind,detail\nperk_x,专长,perk,"{""skill_category"":""perk""}"\nequip_x,装备,equipment,"{""equipment_type"":""weapon""}"\n'
  r=self.c.post('/api/abilities/batch',json={'format':'csv','content':csv,'commit':True})
  self.assertTrue(r.json()['committed'])
  self.assertEqual(self.c.get('/api/entities/perk_x').json()['entity_type'],'skill')


