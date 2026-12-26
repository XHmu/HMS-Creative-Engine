"""Test startup and restart on a fresh database with a separate process."""
import os,sys,subprocess,tempfile
with tempfile.TemporaryDirectory() as d:
    env={**os.environ,"HMS_DATA_DIR":d}
    first="""from fastapi.testclient import TestClient
from backend.app.main import app
with TestClient(app) as c:
 r=c.post('/api/entities',json={'id':'restart_test','name':'persisted','entity_type':'character'})
 assert r.status_code==200,r.text
"""
    second="""from fastapi.testclient import TestClient
from backend.app.main import app
with TestClient(app) as c:
 assert c.get('/api/entities/restart_test').json()['name']=='persisted'
 assert len([b for b in c.get('/api/backups').json() if 'auto' in b['name']])==1
"""
    for code in (first,second): subprocess.run([sys.executable,"-c",code],env=env,check=True)
print("PASS: persistence and automatic backup deduplication across restart")
