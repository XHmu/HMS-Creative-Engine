import json,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class QueueTests(unittest.TestCase):
 def test_priority_and_status_preserved(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'audit.json';p.write_text(json.dumps({'findings':[{'code':'unknown','status':'unknown'},{'code':'broken','status':'failed'}]}),encoding='utf8')
   q=json.loads(subprocess.check_output([sys.executable,str(ROOT/'tools/build_review_queue.py'),str(p)],text=True));self.assertEqual(q['items'][0]['code'],'broken');self.assertEqual(q['items'][1]['status'],'unknown');self.assertTrue(q['read_only'])
