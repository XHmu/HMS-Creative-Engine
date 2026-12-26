"""Targeted 0.2.2 tests; all DBs and mock install roots are temporary."""
from contextlib import closing
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from backend.app.core.config import (DataLocationError, resolve_data_dir,
    require_prepared_database, workspace_root)
from tools.prepare_shared_data import initialize_shared

ROOT=Path(__file__).resolve().parents[1]
LEGACY=(ROOT/"tests/fixtures/schema_0_2_0.sql").read_text(encoding="utf-8")

class SharedDataTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name)
        self.home=self.base/"HMS-Creative-Engine"
        self.home.mkdir()
        self.install=self.home/"HMS-Creative-Engine-0.2.2"/"HMS-Creative-Engine-0.2.2"
        self.install.mkdir(parents=True)
        self.source=self.home/"Historical Version"/"HMS-Creative-Engine-0.2.0"/"data"
        self.source.mkdir(parents=True)
        with closing(sqlite3.connect(self.source/"hms.db")) as c, c:
            c.executescript(LEGACY)
            c.execute("INSERT INTO entities(id,entity_type,name,created_at,updated_at) VALUES(?,?,?,?,?)",
                      ("legacy","character","旧资料","2025-01-01","2025-01-01"))
        (self.source/"backups").mkdir()
        shutil.copy2(self.source/"hms.db",self.source/"backups"/"legacy.db")

    def test_flat_nested_override_and_unrecognized_root(self):
        expected=self.home/"data"
        self.assertEqual(resolve_data_dir(self.install,{}),(expected,"shared"))
        self.assertEqual(resolve_data_dir(self.install.parent,{}),(expected,"shared"))
        self.assertEqual(resolve_data_dir(self.install,{"HMS_DATA_DIR":str(self.base/"testing")}),
                         (self.base/"testing","custom"))
        for override in ("","relative"):
            with self.assertRaises(DataLocationError):
                resolve_data_dir(self.install,{"HMS_DATA_DIR":override})
        with self.assertRaises(DataLocationError):
            workspace_root(self.base/"somewhere"/"version")
        with self.assertRaises(DataLocationError):
            require_prepared_database(expected,"shared")
        self.assertFalse(expected.exists())
        expected.mkdir()
        (expected/"hms.db").touch()
        with self.assertRaises(DataLocationError):
            require_prepared_database(expected,"shared")
        self.assertEqual((expected/"hms.db").stat().st_size,0)
    def test_copy_into_empty_directory_no_overwrite(self):
        destination=self.home/"data";destination.mkdir()
        prior=(self.source/"hms.db").read_bytes()
        self.assertEqual(initialize_shared(self.install,source=self.source),destination)
        self.assertEqual(prior,(self.source/"hms.db").read_bytes())
        self.assertTrue((destination/"backups/legacy.db").is_file())
        with closing(sqlite3.connect(destination/"hms.db")) as c, c:
            self.assertEqual(c.execute("SELECT count(*) FROM entities").fetchone()[0],1)
            self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0],0)
        original=(destination/"hms.db").read_bytes()
        with self.assertRaises(ValueError): initialize_shared(self.install,source=self.source)
        with self.assertRaises(ValueError): initialize_shared(self.install,new=True)
        self.assertEqual(original,(destination/"hms.db").read_bytes())
    def test_nonempty_or_wrong_source_rejected(self):
        destination=self.home/"data";destination.mkdir()
        guard=destination/"keep.txt";guard.write_text("do not remove")
        with self.assertRaises(ValueError): initialize_shared(self.install,source=self.source)
        self.assertEqual(guard.read_text(),"do not remove")
        guard.unlink()
        wrong=self.base/"wrong";wrong.mkdir()
        with closing(sqlite3.connect(wrong/"hms.db")) as c, c: c.execute("CREATE TABLE wrong(x)")
        with self.assertRaises(ValueError): initialize_shared(self.install,source=wrong)
        self.assertEqual(list(destination.iterdir()),[])
        test=self.base/"acceptance-data";test.mkdir()
        shutil.copy2(self.source/"hms.db",test/"hms.db")
        with self.assertRaises(ValueError): initialize_shared(self.install,source=test)
        self.assertEqual(list(destination.iterdir()),[])
    def test_explicit_fresh_project(self):
        newdir=initialize_shared(self.install,new=True)
        require_prepared_database(newdir,"shared")
        with closing(sqlite3.connect(newdir/"hms.db")) as c, c:
            self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0],8)
            self.assertEqual(c.execute("SELECT count(*) FROM entities").fetchone()[0],0)
        with self.assertRaises(ValueError): initialize_shared(self.install,new=True)

    def test_real_app_two_installations_same_data(self):
        other=self.home/"HMS-Creative-Engine-next"
        other.mkdir()
        for loc in (self.install,other):
            shutil.copytree(ROOT/"backend",loc/"backend",ignore=shutil.ignore_patterns("__pycache__"))
        env={k:v for k,v in os.environ.items() if k not in ("HMS_DATA_DIR","PYTHONPATH")}
        env["PYTHONUTF8"]="1"
        def run(loc,code,expected=0):
            result=subprocess.run([sys.executable,"-c",code],cwd=loc,env=env,
                                  capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=30)
            self.assertEqual(result.returncode,expected,result.stdout+result.stderr)
            return result
        boot="from fastapi.testclient import TestClient\nfrom backend.app.main import app, DATA\nfrom pathlib import Path\nassert DATA.resolve() == Path(%r).resolve()\n" % str(self.home / "data")
        missing=boot+"with TestClient(app): pass"
        result=subprocess.run([sys.executable,"-c",missing],cwd=self.install,env=env,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=30)
        self.assertNotEqual(result.returncode,0)
        self.assertIn("公共数据库尚未准备",result.stderr)
        self.assertFalse((self.home/"data").exists())
        original=(self.source/"hms.db").read_bytes()
        initialize_shared(self.install,source=self.source)
        run(self.install,boot+"""with TestClient(app) as c:
 h=c.get('/api/health').json()
 assert h['version']=='0.5.0-dev' and h['schema_version']==8 and h['data_mode']=='shared',h
 assert c.get('/api/entities/legacy').status_code==200
 assert c.post('/api/entities',json={'id':'persisted','entity_type':'character','name':'persisted'}).status_code==200
 assert c.post('/api/backups').status_code==200
""")
        run(other,boot+"""with TestClient(app) as c:
 assert c.get('/api/entities/persisted').json()['name']=='persisted'
 assert any('manual' in x['name'] for x in c.get('/api/backups').json())
 assert len(c.get('/api/entities?include_archived=true').json())==2
""")
        self.assertFalse((self.install/"data").exists())
        self.assertFalse((other/"data").exists())
        self.assertEqual(original,(self.source/"hms.db").read_bytes())
        self.assertTrue(list((self.home/"data/backups").glob("*pre-upgrade*.db")))
        # Future schema still rejected by the real app.
        with closing(sqlite3.connect(self.home/"data/hms.db")) as c, c: c.execute("PRAGMA user_version=99")
        result=subprocess.run([sys.executable,"-c",missing],cwd=other,env=env,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=30)
        self.assertNotEqual(result.returncode,0)
        self.assertIn("不支持的数据库版本",result.stderr)
if __name__=="__main__": unittest.main()
