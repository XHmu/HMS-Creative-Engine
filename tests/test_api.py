import os,tempfile,unittest,sqlite3,json,re
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend.app import main
from backend.app.services import storage

class FoundationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        db = data / "hms.db"
        cls.enterClassContext(patch.dict(os.environ, {"HMS_DATA_DIR": str(data)}))
        cls.enterClassContext(patch.multiple(
            main, DATA=data, DB=db, BACKUPS=data/"backups", DATA_MODE="custom",
            connect=lambda path=db: storage.connect(path),
        ))
        # simulate an old SQLite database with a pre-existing entry
        with closing(sqlite3.connect(db)) as c, c:
            legacy=(Path(__file__).parent/"fixtures/schema_0_2_0.sql").read_text(encoding="utf-8-sig")
            # 0.1.1 ORM had Python-side defaults rather than SQL server-side defaults.
            legacy=re.sub(r"DEFAULT (?:'[^']*'|CURRENT_TIMESTAMP|[0-9]+)", "", legacy)
            c.executescript(legacy)
            c.execute("INSERT INTO entities(id,entity_type,name,source_type,canon_status,status,current_version,metadata,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",('old_character','character','旧版资料','fanmade','proposed','active',1,'{}','2025-01-01','2025-01-01'))
        cls.client = cls.enterClassContext(TestClient(main.app))

    def test_manual_calculation_with_ordinary_source(self):
        source = self.client.post("/api/sources", json={"title":"普通测试出处"}).json()
        attr = self.client.post("/api/mechanics/attributes", json={"key":"manual_test","name":"手动测试"}).json()
        response = self.client.post("/api/characters/old_character/calculate", json={"base":[{
            "attribute_id":attr["id"], "status":"known", "value":12, "source_id":source["id"],
            "evidence_level":"手工测试",
        }]})
        self.assertEqual(response.status_code, 200, response.text)
        trace = response.json()["trace"][0]
        self.assertEqual((trace["after"],trace["input_kind"],trace["source_id"],trace["evidence_level"]),
                         (12,"manual",source["id"],"手工测试"))

    def test_manual_simulation_does_not_require_canon_source(self):
        attr = self.client.post("/api/mechanics/attributes", json={"key":"simulation_test","name":"模拟测试"}).json()
        response = self.client.post("/api/characters/old_character/calculate", json={"base":[{
            "attribute_id":attr["id"], "status":"derived", "value":9,
            "evidence_level":"B", "derivation":"手动模拟前提",
        }]})
        self.assertEqual(response.status_code, 200, response.text)
        trace = response.json()["trace"][0]
        self.assertEqual((trace["after"], trace["input_kind"], trace["source_id"]), (9, "manual", None))

    def test_workflow(self):
        c=self.client
        def call(method,path,body=None):
            if method=="PUT" and path.startswith("/api/entities/"):
                v=c.get(path).json();body={**body,"expected_version":v["current_version"],"expected_revision":v["revision_token"]}
            if method=="DELETE" or (method=="POST" and ("/rollback/" in path or path.endswith("/unarchive"))):
                entity_url="/".join(path.split("/")[:4])
                v=c.get(entity_url).json();path += "?expected_version="+str(v["current_version"])+"&expected_revision="+v["revision_token"]
            r=c.request(method,path,json=body) if body is not None else c.request(method,path)
            self.assertLess(r.status_code,300,r.text);return r.json()
        self.assertEqual(call("GET","/api/health")["version"],"0.5.0-dev")
        self.assertEqual(call("GET","/api/entities/old_character")["name"],"旧版资料")
        self.assertTrue(any("pre-upgrade" in b["name"] for b in call("GET","/api/backups")))
        self.assertTrue(any("auto" in b["name"] for b in call("GET","/api/backups")))
        source=call("POST","/api/sources",{"title":"测试出处","chapter_number":1})
        prof=call("POST","/api/entities",{"name":"原创职业","entity_type":"profession","detail":{"growth_rules_json":{"strength":2}}})
        skill=call("POST","/api/entities",{"name":"原创技能","entity_type":"skill","detail":{"max_level":3,"profession_id":prof["id"]}})
        equip=call("POST","/api/entities",{"name":"原创装备","entity_type":"equipment","detail":{"durability":5}})
        p={"name":"原创人物","entity_type":"character","aliases":["别名甲"],"detail":{"background":"初始","extra_data":{"level":1}},"sources":[{"source_id":source["id"]}],"provenance":[{"field_path":"background","source_id":source["id"]}],"relations":[{"target_entity_id":skill["id"],"relation_type":"掌握"}]}
        person=call("POST","/api/entities",p);eid=person["id"];url="/api/entities/"+eid
        self.assertEqual(call("GET","/api/entities?q=别名甲")[0]["id"],eid)
        p["name"]="修改后";p["detail"]["background"]="修改"
        self.assertEqual(call("PUT",url,p)["current_version"],2)
        self.assertEqual(call("POST",url+"/rollback/1")["detail"]["background"],"初始")
        self.assertEqual(len(call("GET",url+"/versions")),3)
        call("DELETE",url);self.assertFalse(any(x["id"]==eid for x in call("GET","/api/entities")))
        call("POST",url+"/unarchive")
        self.assertEqual(call("GET",url)["status"],"active")
        invalid={**p,"detail":{"extra_data":"not json"}}
        self.assertEqual(c.put(url,json={**invalid,"expected_version":call("GET",url)["current_version"],"expected_revision":call("GET",url)["revision_token"]}).status_code,400)
        self.assertEqual(call("GET",url)["name"],"原创人物")
        invalid={**p,"relations":[{"target_entity_id":"nonexistent","relation_type":"掌握"}]}
        self.assertEqual(c.put(url,json={**invalid,"expected_version":call("GET",url)["current_version"],"expected_revision":call("GET",url)["revision_token"]}).status_code,409)
        before=call("GET","/api/export")
        backup=call("POST","/api/backups")["name"]
        call("DELETE",url)
        call("POST","/api/backups/restore/"+backup)
        self.assertEqual(call("GET",url)["status"],"active")
        bad=json.loads(json.dumps(before));bad["tables"]["entities"][0]["source_type"]="bad"
        self.assertEqual(c.post("/api/import?confirm=true",json=bad).status_code,400)
        self.assertEqual(call("GET","/api/export"),before)
        call("DELETE",url)
        call("POST","/api/import?confirm=true",before)
        self.assertEqual(call("GET","/api/export"),before)
        self.assertTrue(call("GET","/api/integrity")["ok"])
        dist=Path(__file__).resolve().parents[1]/"frontend/dist"
        if (dist/"index.html").is_file():
            self.assertEqual(c.get("/").status_code,200)
            assets=dist/"assets"
            if assets.is_dir():
                for f in assets.iterdir():
                    if f.is_file():
                        self.assertEqual(c.get("/assets/"+f.name).status_code,200)
        else:
            # Python-only test runs do not implicitly build the frontend.
            # The API must report the actionable missing-build state, not crash.
            response=c.get("/")
            self.assertEqual(response.status_code,503)
            self.assertIn("前端尚未构建",response.text)
        self.assertEqual(c.get("/api/health",headers={"host":"evil.example"}).status_code,403)
if __name__=="__main__": unittest.main()
