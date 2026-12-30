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

    def test_health_reports_data_counts(self):
        payload = self.client.get("/api/health").json()
        self.assertEqual(payload["version"], "0.7.0-dev")
        self.assertEqual(payload["schema_version"], 8)
        self.assertTrue({
            "entities", "source_references", "character_snapshots",
            "growth_events", "skills", "equipment",
        }.issubset(payload["counts"]))
        self.assertIn("skill_source_linked", payload["counts"])
        self.assertIn("profession_source_pending", payload["counts"])
        self.assertIn("character_skill_instances", payload["counts"])
        self.assertEqual(payload["counts"]["character_skill_instances"], 0)
        schema9 = self.client.get("/api/schema9/status").json()
        self.assertEqual(schema9["schema_version"], 8)
        self.assertEqual(schema9["formal_target"]["table_count"], 54)
        self.assertFalse(schema9["formal_target"]["ready"])
        v2_schema = self.client.get("/api/v2/schema").json()
        self.assertEqual(v2_schema["architecture"], "HMS-SCHEMA-002")
        self.assertEqual(v2_schema["schema_version"], 8)
        self.assertFalse(v2_schema["staging_enabled"])
        self.assertEqual(self.client.get("/api/v2/continuities").status_code, 503)
        preview = self.client.get("/api/pilot/preview")
        self.assertEqual(preview.status_code, 200)
        self.assertIn("available", preview.json())
        self.assertEqual(self.client.get("/api/characters/missing-character/timeline").status_code, 404)
        preview_path = Path(main.DATA).parent / "import_preview.json"
        preview_path.write_text("{invalid", encoding="utf-8")
        try:
            self.assertFalse(self.client.get("/api/pilot/preview").json()["available"])
        finally:
            preview_path.unlink(missing_ok=True)
        self.assertGreaterEqual(payload["counts"]["entities"], 1)

    def test_character_source_snapshot_and_growth_queries(self):
        c = self.client
        source = c.post("/api/sources", json={"title":"章节查询测试来源", "chapter_number": 3}).json()
        before = c.get("/api/entities/old_character").json()
        snapshot = c.post("/api/characters/old_character/snapshots", json={
            "chapter": 3, "name": "旧版资料 · 第3章", "source_id": source["id"],
            "evidence": "测试证据", "attributes": [],
            "expected_version": before["current_version"],
            "expected_revision": before["revision_token"],
        })
        self.assertEqual(snapshot.status_code, 201, snapshot.text)
        listed = c.get("/api/characters/old_character/snapshots")
        self.assertEqual(listed.status_code, 200)
        self.assertTrue(any(row["chapter"] == 3 for row in listed.json()))
        state = c.get("/api/characters/old_character/growth")
        self.assertEqual(state.status_code, 200)
        event = c.post("/api/characters/old_character/growth", json={
            "kind": "manual_adjustment", "chapter": 3,
            "expected_growth_revision": state.json()["revision"],
            "expected_epoch": state.json()["epoch"],
            "source_id": source["id"], "evidence": "测试成长事件",
            "before": {"level": 1}, "after": {"level": 2},
        })
        self.assertEqual(event.status_code, 201, event.text)
        self.assertGreater(event.json()["revision"], state.json()["revision"])
        timeline = c.get("/api/characters/old_character/timeline")
        self.assertEqual(timeline.status_code, 200)
        self.assertTrue(any(item["chapter"] == 3 for item in timeline.json()["snapshots"]))
        self.assertTrue(any(item["chapter"] == 3 for item in timeline.json()["growth_events"]))
        snapshot = next(item for item in timeline.json()["snapshots"] if item["chapter"] == 3)
        self.assertTrue(snapshot["source_id"])
        capabilities = c.get("/api/characters/old_character/simulation-capabilities").json()
        self.assertIn("chapter_snapshot_reading", capabilities["safe"])
        self.assertIn("ownership_inference", capabilities["blocked"])
        self.assertEqual(capabilities["instances"]["skills"], 0)
        self.assertTrue(any("交付包" in reason for reason in capabilities["reasons"]))
        self.assertIn("chapter_snapshot_reading", capabilities["safe"])
        self.assertIn("rule_version_growth", capabilities["safe"])

    def test_ability_source_trace_round_trip(self):
        c = self.client
        source = c.post("/api/sources", json={"title":"技能装备来源测试", "chapter_number": 12}).json()
        skill = c.post("/api/entities", json={
            "name": "来源追溯技能", "entity_type": "skill",
            "sources": [{"source_id": source["id"], "evidence_type": "explicit", "notes": "PILOT 001-050; raw record SK-001"}],
            "detail": {"skill_category": "skill"},
        })
        equipment = c.post("/api/entities", json={
            "name": "来源追溯装备", "entity_type": "equipment",
            "sources": [{"source_id": source["id"], "evidence_type": "explicit", "notes": "PILOT 051-100; source_record_id EQ-002"}],
            "detail": {"equipment_type": "test"},
        })
        self.assertEqual(c.get("/api/entities/" + skill.json()["id"]).json()["sources"][0]["notes"], "PILOT 001-050; raw record SK-001")
        self.assertEqual(c.get("/api/entities/" + equipment.json()["id"]).json()["sources"][0]["notes"], "PILOT 051-100; source_record_id EQ-002")
        versions = c.get("/api/entities/" + skill.json()["id"] + "/versions")
        self.assertEqual(versions.status_code, 200)
        self.assertEqual(versions.json()[0]["version_number"], 1)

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
        self.assertEqual(call("GET","/api/health")["version"],"0.7.0-dev")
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
