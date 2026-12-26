"""Verify persistence using two isolated process starts."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIRST = """from fastapi.testclient import TestClient
from backend.app.main import app
with TestClient(app) as c:
 r=c.post('/api/entities',json={'id':'restart_test','name':'persisted','entity_type':'character'})
 assert r.status_code==200,r.text
"""
SECOND = """from fastapi.testclient import TestClient
from backend.app.main import app
with TestClient(app) as c:
 assert c.get('/api/entities/restart_test').json()['name']=='persisted'
 assert len([b for b in c.get('/api/backups').json() if 'auto' in b['name']])==1
"""


class RestartTests(unittest.TestCase):
    def test_restart(self):
        with tempfile.TemporaryDirectory() as data:
            env = {**os.environ, "HMS_DATA_DIR": data, "PYTHONUTF8": "1"}
            for code in (FIRST, SECOND):
                result = subprocess.run(
                    [sys.executable, "-B", "-c", code], cwd=ROOT, env=env,
                    capture_output=True, encoding="utf-8", timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
