"""Regression tests. Every test uses an isolated temporary data directory."""
import importlib, json, os, sqlite3, tempfile, unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend.app.services import storage

LEGACY=(Path(__file__).parent/"fixtures/schema_0_2_0.sql").read_text(encoding="utf-8-sig")
class SafetyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data=Path(self.tmp.name)
        self.env=patch.dict(os.environ,{"HMS_DATA_DIR":str(self.data)})
        self.env.start();self.addCleanup(self.env.stop)
        self.m=importlib.reload(importlib.import_module("backend.app.main"))
        self.assertEqual(self.m.DB.resolve(), self.data.resolve() / "hms.db")
    def legacy(self, version=0):
        with closing(sqlite3.connect(self.m.DB)) as db, db:
            db.executescript(LEGACY)
            db.execute(f"PRAGMA user_version={version}")
            for eid,status in (("yCharacter-01","active"),("duplicate","archived")):
                db.execute("INSERT INTO entities(id,entity_type,name,status,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                           (eid,"character","同名人物",status,"2025-01-01 12:02:03","2025-01-01T20:02:03+08:00"))
            db.execute("INSERT INTO entity_versions(entity_id,version_number,snapshot_json) VALUES(?,?,?)",
                       ("yCharacter-01",1,json.dumps({"name":"旧名称","detail":{"background":"旧背景"}})))
    def client(self): return TestClient(self.m.app)
    def create(self,c,name="测试人物",**kwargs):
        r=c.post("/api/entities",json={"name":name,"entity_type":"character",**kwargs})
        self.assertEqual(r.status_code,200,r.text);return r.json()
    def url(self,p): return "/api/entities/"+p["id"]
    def edit(self,c,p,**kwargs):
        return c.put(self.url(p),json={"entity_type":p["entity_type"],"name":p["name"],"expected_version":p["current_version"],"expected_revision":p["revision_token"],**kwargs})
    def export(self,c): return c.get("/api/export").json()
    def restore(self,c,name): return c.post("/api/backups/restore/"+name)
    def test_migration_versions_and_idempotence(self):
        self.legacy(2)
        with self.client() as c:
            self.assertEqual(c.get("/api/health").json()["schema_version"],8)
            rows=c.get("/api/entities?include_archived=true").json()
            self.assertEqual({x["id"] for x in rows},{"yCharacter-01","duplicate"})
            p=c.get("/api/entities/yCharacter-01").json()
            self.assertEqual(p["created_at"],p["updated_at"])
            self.assertIn("extra_data",p["detail"])
            self.assertEqual(len(c.get("/api/entities/duplicate/versions").json()),1)
            self.assertEqual(len(c.get("/api/entities/yCharacter-01/versions").json()),1)
            original=self.export(c)
        with self.client() as c:
            self.assertEqual(self.export(c),original)
            self.assertEqual(len(list(self.m.BACKUPS.glob("*pre-upgrade*.db"))),1)
        old=next(self.m.BACKUPS.glob("*pre-upgrade*.db"))
        with closing(sqlite3.connect(old)) as d, d:
            self.assertEqual(d.execute("PRAGMA user_version").fetchone()[0],2)
            self.assertEqual(d.execute("SELECT count(*) FROM character_profiles").fetchone()[0],0)
    def test_failed_migration_keeps_original(self):
        self.legacy()
        with closing(sqlite3.connect(self.m.DB)) as d, d: d.execute("ALTER TABLE entities ADD COLUMN unknown_field TEXT")
        original=self.m.DB.read_bytes()
        with self.assertRaises(storage.StorageError):
            with self.client(): pass
        self.assertEqual(self.m.DB.read_bytes(),original)
        self.assertEqual(len(list(self.m.BACKUPS.glob("*pre-upgrade*.db"))),1)
    def test_future_database_rejected(self):
        self.legacy(999);original=self.m.DB.read_bytes()
        with self.assertRaises(storage.StorageError):
            with self.client(): pass
        self.assertEqual(self.m.DB.read_bytes(),original)
    def test_failed_publish_keeps_original(self):
        self.legacy();original=self.m.DB.read_bytes()
        real=storage.copy_database
        def copy(src,dst):
            if Path(dst)==self.m.DB: raise sqlite3.OperationalError("injected before publication")
            return real(src,dst)
        with patch.object(storage,"copy_database",side_effect=copy):
            with self.assertRaises(sqlite3.OperationalError):
                with self.client(): pass
        self.assertEqual(self.m.DB.read_bytes(),original)
    def test_legacy_rollback_preserves_omissions(self):
        self.legacy()
        with self.client() as c:
            p=c.get("/api/entities/yCharacter-01").json()
            r=self.edit(c,p,name="新名称",aliases=["新别名"],detail={"background":"新背景","biography":"后来录入"})
            self.assertEqual(r.status_code,200,r.text)
            url=self.url(p)+"/rollback/1"
            v=c.get(url+"/preview").json()
            self.assertFalse(v["snapshot_complete"])
            self.assertNotIn("aliases",v["changes"])
            self.assertEqual(v["changes"]["detail"]["after"]["biography"],"后来录入")
            r=c.post(url,params={k:v[k] for k in ("expected_version","expected_revision")})
            self.assertEqual(r.status_code,200,r.text)
            got=r.json()
            self.assertEqual(got["detail"]["background"],"旧背景")
            self.assertEqual(got["detail"]["biography"],"后来录入")
            self.assertEqual(got["aliases"],["新别名"])
            self.assertEqual(got["current_version"],3)
    def test_full_rollback_can_clear_and_stale_preview_rejected(self):
        with self.client() as c:
            p=self.create(c)
            r=self.edit(c,p,aliases=["后来"],detail={"biography":"后来"})
            self.assertEqual(r.status_code,200,r.text)
            q=r.json();url=self.url(p)+"/rollback/1"
            v=c.get(url+"/preview").json()
            self.assertTrue(v["snapshot_complete"])
            self.assertEqual(v["changes"]["aliases"]["after"],[])
            r=self.edit(c,q,name="再次修改");self.assertEqual(r.status_code,200,r.text)
            params={k:v[k] for k in ("expected_version","expected_revision")}
            self.assertEqual(c.post(url,params=params).status_code,409)
            fresh=c.get(url+"/preview").json()
            r=c.post(url,params={k:fresh[k] for k in params})
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(r.json()["aliases"],[])
            self.assertIsNone(r.json()["detail"]["biography"])
    def test_invalid_imports_do_not_replace(self):
        with self.client() as c:
            p=self.create(c);original=self.export(c)
            mutations=[
                lambda t:t.pop("equipment"),
                lambda t:t["entities"][0].update(unknown_field=7),
                lambda t:t["entity_versions"][0].update(snapshot_json=json.dumps({"id":"wrong","name":"wrong"})),
                lambda t:t["entity_versions"][0].update(snapshot_json=json.dumps({"_snapshot_format":1,"name":"partial"})),
                lambda t:t["character_profiles"][0].update(extra_data="broken"),
                lambda t:t["entity_versions"][0].update(version_number=8),
                lambda t:t["entities"][0].update(current_version=0),
                lambda t:t["entities"][0].update(created_at="not a date"),
            ]
            for mutate in mutations:
                with self.subTest(mutate=mutate):
                    payload=json.loads(json.dumps(original));mutate(payload["tables"])
                    r=c.post("/api/import?confirm=true",json=payload)
                    self.assertIn(r.status_code,(400,409),r.text)
                    self.assertEqual(self.export(c),original)
            self.assertEqual(c.post("/api/import",json=original).status_code,400)
            self.assertEqual(len(list(self.m.BACKUPS.glob("*pre-import*.db"))),0)
    def test_profession_references_and_cycles(self):
        with self.client() as c:
            a=self.create(c,"职业甲",entity_type="profession")
            b=self.create(c,"职业乙",entity_type="profession",detail={"parent_profession_id":a["id"]})
            p=self.create(c)
            self.assertEqual(self.edit(c,a,detail={"parent_profession_id":b["id"]}).status_code,409)
            r=c.post("/api/entities",json={"name":"非法技能","entity_type":"skill","detail":{"profession_id":p["id"]}})
            self.assertEqual(r.status_code,400)
            self.create(c,"技能",entity_type="skill",detail={"profession_id":b["id"]})
            self.assertEqual(self.edit(c,b,name="有效职业").status_code,200)
            self.assertTrue(c.get("/api/integrity").json()["ok"])
    def test_restore_corrupt_and_future_and_revision_epoch(self):
        with self.client() as c:
            p=self.create(c);original=self.export(c)
            name=c.post("/api/backups").json()["name"]
            (self.m.BACKUPS/"bad.db").write_bytes(b"not sqlite")
            self.assertEqual(self.restore(c,"bad.db").status_code,400)
            storage.copy_database(self.m.BACKUPS/name,self.m.BACKUPS/"future.db")
            with closing(sqlite3.connect(self.m.BACKUPS/"future.db")) as d, d: d.execute("PRAGMA user_version=999")
            self.assertEqual(self.restore(c,"future.db").status_code,400)
            self.assertEqual(self.export(c),original)
            self.assertEqual(self.restore(c,name).status_code,200)
            self.assertEqual(self.export(c),original)
            self.assertEqual(self.edit(c,p,name="过期修改").status_code,409)
            fresh=c.get(self.url(p)).json()
            self.assertEqual(c.post("/api/import?confirm=true",json=original).status_code,200)
            self.assertEqual(self.edit(c,fresh,name="过期修改").status_code,409)
            self.assertEqual(len(list(self.m.BACKUPS.glob("*pre-restore*.db"))),1)
    def test_lock_and_legacy_restore(self):
        self.legacy()
        with self.client() as c:
            with self.assertRaises(storage.StorageError):
                with storage.data_lock(self.data): pass
            name=next(self.m.BACKUPS.glob("*pre-upgrade*.db")).name
            self.create(c,"后来资料")
            r=self.restore(c,name);self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(len(c.get("/api/entities?include_archived=true").json()),2)
            self.assertTrue(c.get("/api/integrity").json()["ok"])
            self.assertEqual(len(list(self.m.BACKUPS.glob("*pre-restore*.db"))),1)
    def test_copy_upgrade_with_wal_and_no_overwrite(self):
        from tools.prepare_upgrade import prepare
        self.legacy()
        self.m.BACKUPS.mkdir()
        (self.m.BACKUPS/"preserved.txt").write_text("backup")
        with tempfile.TemporaryDirectory() as target:
            dest=Path(target)/"data"
            with closing(sqlite3.connect(self.m.DB)) as writer, writer:
                writer.execute("PRAGMA journal_mode=WAL")
                writer.execute("PRAGMA wal_autocheckpoint=0")
                writer.execute("UPDATE entities SET description='WAL data' WHERE id='duplicate'")
                writer.commit()
                prepare(self.data,dest)
                with closing(sqlite3.connect(dest/"hms.db")) as db, db:
                    self.assertEqual(db.execute("SELECT description FROM entities WHERE id='duplicate'").fetchone()[0],"WAL data")
                    self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],0)
                    self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0],"delete")
                self.assertEqual((dest/"backups/preserved.txt").read_text(encoding="utf-8-sig"),"backup")
                with self.assertRaises(ValueError): prepare(self.data,dest)
                self.assertEqual(writer.execute("PRAGMA user_version").fetchone()[0],0)
    def test_backup_is_standalone_and_failure_preserves_live(self):
        with self.client() as c:
            p=self.create(c)
            name=c.post("/api/backups").json()["name"]
            backup=self.m.BACKUPS/name
            with closing(sqlite3.connect(backup)) as db, db:
                self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0],"delete")
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")
            self.assertFalse(Path(str(backup)+"-wal").exists())
            fresh=self.edit(c,p,name="new");self.assertEqual(fresh.status_code,200)
            before=self.export(c)
            real=storage.copy_database
            def copy(src,dst):
                if Path(dst)==self.m.DB: raise sqlite3.OperationalError("before publication")
                return real(src,dst)
            with patch.object(storage,"copy_database",side_effect=copy):
                self.assertEqual(self.restore(c,name).status_code,400)
            self.assertEqual(self.export(c),before)
            self.assertEqual(len(list(self.m.BACKUPS.glob("*pre-restore*.db"))),1)
if __name__=="__main__": unittest.main()
