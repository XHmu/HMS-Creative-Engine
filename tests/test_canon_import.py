"""Canon candidate acceptance on disposable application databases."""
from contextlib import closing
from copy import deepcopy
import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import main
from backend.app.services import storage
from backend.app.services.canon_vigor import VigorRules
from tools.audit_canon_csv import audit

FIXTURES = Path(__file__).resolve().parents[1] / "docs/canon"


class CanonImportTests(unittest.TestCase):
    def setUp(self):
        data = Path(self.enterContext(tempfile.TemporaryDirectory()))
        db = self.db = data / "hms.db"
        self.enterContext(patch.multiple(main, DATA=data, DB=db, BACKUPS=data / "backups",
                                         DATA_MODE="custom", connect=lambda path=db: storage.connect(path)))
        self.client = self.enterContext(TestClient(main.app))
        self.assertEqual(Path(self.client.get("/api/health").json()["data_dir"]), data)
        self.batch = json.loads((FIXTURES/"han-xiao-233.json").read_text(encoding="utf8"))

    def submit(self, batch=None, *, commit=False):
        response = self.client.post("/api/canon/import", params={"commit": commit}, json=batch or self.batch)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def snapshot_reference(self, key, *, chapter=233, component="value"):
        snapshots = self.client.get("/api/characters/canon_han_xiao/snapshots").json()
        snapshot_id = next(row["id"] for row in snapshots if row["chapter"] == chapter)
        attrs = self.client.get("/api/mechanics/attributes").json()
        attribute_id = next(row["id"] for row in attrs if row["key"] == key)
        return {"snapshot_id":snapshot_id, "attribute_id":attribute_id, "component":component}

    def calculate(self, **body):
        return self.client.post("/api/characters/canon_han_xiao/calculate", json=body)

    def test_preview_commit_history_and_duplicate(self):
        report = self.submit()
        self.assertEqual(report["counts"], dict(new=1, updated=0, duplicate=0, conflict=0, invalid=0))
        self.assertFalse(report["committed"])
        self.assertEqual(self.client.get("/api/entities").json(), [])
        self.assertTrue(self.submit(commit=True)["committed"])
        path = "/api/characters/canon_han_xiao/snapshots"
        self.assertEqual(len(self.client.get(path).json()), 1)
        sid = self.client.get(path).json()[0]["id"]
        snapshot = self.client.get(f"{path}/{sid}").json()
        values = {x["name"]: (x["id"], x) for x in self.client.get("/api/mechanics/attributes").json()}
        observed = {row["attribute_id"]: row for row in snapshot["attributes"]}
        self.assertEqual([observed[values[name][0]]["value"] for name in
                          ("力量","敏捷","耐力","智力","神秘","魅力","幸运")], [83,134,109,272,11,6,1])
        self.assertEqual(snapshot["total_level"], 60)
        self.assertEqual(snapshot["free_attribute_points"], 0)
        for label, value in (("生命",4306),("体力",4245),("气力",1900)):
            row = observed[values[label][0]]
            self.assertEqual((row["current_value"],row["maximum_value"],row["status"]), (value,value,"known"))
        context = snapshot["growth_context"]
        self.assertEqual(context["canon"]["source"]["source_type"], "author_character_card")
        self.assertEqual(context["canon"]["source"]["verification_status"], "transcribed")
        self.assertFalse(context["canon"]["confirmed_fact"])
        attributes = {row["attribute_id"]: row for row in context["canon"]["snapshot"]["attributes"]}
        self.assertEqual(attributes["stamina"]["formula_status"], "unverified")
        self.assertEqual(attributes["health"]["formula_status"], "unverified")
        self.assertIn("待补完", context["canon"]["equipment_note"])
        self.assertEqual(sum(job["level"] for job in context["canon"]["professions"]), 60)
        self.assertFalse(context["equipment"])
        live = self.client.get("/api/characters/canon_han_xiao/growth").json()
        self.assertFalse(live["equipment"] or live["professions"] or live["events"])
        self.assertEqual(self.submit(commit=True)["counts"]["duplicate"], 1)
        duplicate = deepcopy(self.batch)
        duplicate["records"][0]["data_id"] = "alternate_evidence_id"
        self.assertEqual(self.submit(duplicate, commit=True)["counts"]["duplicate"], 1)
        self.assertEqual(len(self.client.get(path).json()), 1)
        self.assertEqual(self.client.get(f"{path}/{sid}").json(), snapshot)

    def test_formal_environment_blocks_commit_but_allows_preview(self):
        with closing(storage.connect(self.db)) as db:
            before_entities = db.execute("SELECT count(*) FROM entities").fetchone()[0]
            before_snapshots = db.execute("SELECT count(*) FROM character_snapshots").fetchone()[0]
        with patch.object(main, "runtime_environment", lambda: "formal"):
            blocked = self.client.post("/api/canon/import", params={"commit": "true"}, json=self.batch)
            self.assertEqual(blocked.status_code, 403)
            preview = self.client.post("/api/canon/import", json=self.batch)
            self.assertEqual(preview.status_code, 200)
            report = preview.json()
            self.assertFalse(report["committed"])
            self.assertEqual(report["counts"]["new"], 1)
        with closing(storage.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM entities").fetchone()[0], before_entities)
            self.assertEqual(db.execute("SELECT count(*) FROM character_snapshots").fetchone()[0], before_snapshots)

    def test_evidence_grade_and_verification_are_independent(self):
        source = self.batch["records"][0]["source"]
        for status in ("unverified", "transcribed", "verified", "disputed", "rejected"):
            with self.subTest(status=status):
                source["verification_status"] = status
                item = self.submit()["records"][0]
                self.assertEqual(item["incoming"]["source"]["grade"], "A")
                self.assertEqual(item["incoming"]["source"]["verification_status"], status)
                self.assertEqual(item["incoming"]["confirmed_fact"], status == "verified")
                if status in ("disputed", "rejected"):
                    self.assertEqual(item["status"], "conflict" if status == "disputed" else "invalid")
                    self.assertFalse(self.submit(commit=True)["committed"])
        self.assertEqual(self.client.get("/api/entities").json(), [])
        source["verification_status"] = "unverified"
        self.assertTrue(self.submit(commit=True)["committed"])

    def test_source_fields_and_missing_chapter_remain_distinct(self):
        source = self.batch["records"][0]["source"]
        source.pop("chapter")
        source["source_type"] = "novel_text"
        source["quote"] = ""
        self.assertTrue(self.submit(commit=True)["committed"])
        stored = self.client.get("/api/sources").json()[0]
        self.assertEqual(stored["canon_evidence"]["source_type"], "novel_text")
        self.assertEqual(stored["canon_evidence"]["summary"], source["summary"])
        self.assertIsNone(stored["chapter_number"])
        self.assertIsNone(stored["quote"])
        raw = self.client.get("/api/export").json()
        self.assertEqual(raw["version"], 7)
        raw_source = raw["tables"]["source_references"][0]
        self.assertIsNone(raw_source["quote"])
        self.assertNotIn("canon_evidence", raw_source)
        response = self.client.post("/api/import?confirm=true", json=raw)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.submit()["counts"]["duplicate"], 1)

    def test_unverified_conflict_does_not_override_verified_evidence(self):
        candidate = self.batch["records"][0]
        candidate["source"]["verification_status"] = "verified"
        candidate["source"]["quote"] = "合成测试引用"
        self.assertTrue(self.submit(commit=True)["committed"])
        changed = deepcopy(self.batch)
        changed_candidate = changed["records"][0]
        changed_candidate["source"]["verification_status"] = "unverified"
        changed_candidate["snapshot"]["attributes"][0]["value"] = 84
        report = self.submit(changed, commit=True)
        self.assertFalse(report["committed"])
        conflict = report["records"][0]
        self.assertEqual(conflict["existing"][0]["source"]["verification_status"], "verified")
        self.assertEqual(conflict["existing"][0]["snapshot"]["attributes"][0]["value"], 83)
        self.assertEqual(conflict["incoming"]["snapshot"]["attributes"][0]["value"], 84)
        source = self.client.get("/api/sources").json()[0]
        self.assertEqual(source["quote"], "合成测试引用")
        self.assertTrue(source["confirmed_fact"])

    def test_rejected_stored_source_is_ineligible_for_calculation(self):
        candidate = self.batch["records"][0]
        candidate["source"]["verification_status"] = "verified"
        self.assertTrue(self.submit(commit=True)["committed"])
        source = candidate["source"]["id"]
        reference = self.snapshot_reference("strength")
        attr = reference["attribute_id"]
        body = {"snapshot_inputs":[reference]}
        path = "/api/characters/canon_han_xiao/calculate"
        self.assertEqual(self.client.post(path,json=body).status_code, 200)
        # Simulate a rejection in a previously saved evidence archive.
        with closing(storage.connect(self.db)) as conn, conn:
            conn.execute("UPDATE source_references SET notes=json_set(notes, '$.canon_evidence.verification_status', 'rejected') WHERE id=?", (source,))
        response = self.client.post(path,json=body)
        self.assertEqual(response.status_code, 400)
        self.assertIn("已否决", response.json()["detail"])
        body = {"base":[{"attribute_id":attr,"value":83,"status":"known"}]}
        body["effects"] = [{"phase":"condition","attribute_id":attr,"operation":"add","amount":1,
                            "source_id":source,"rule_version":"1","evidence_level":"A","description":"合成效果"}]
        self.assertEqual(self.client.post(path,json=body).status_code, 400)

    def test_verified_mixed_grades_are_resolved_from_snapshot(self):
        candidate = self.batch["records"][0]
        candidate["source"]["verification_status"] = "verified"
        attrs = {row["attribute_id"]:row for row in candidate["snapshot"]["attributes"]}
        attrs["stamina"].update(status="derived", evidence_level="B", derivation="合成计算前提")
        for key, grade in (("mystery", "C"), ("luck", "D")):
            attrs[key].update(status="unknown", evidence_level=grade, value=None)
        self.assertTrue(self.submit(commit=True)["committed"])
        references = [self.snapshot_reference(key, component=component) for key, component in
                      (("strength","value"),("stamina","maximum_value"),("mystery","value"),("luck","value"))]
        response = self.calculate(snapshot_inputs=references)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual([r["value"] for r in result["attributes"]], [83,4245,None,None])
        self.assertEqual([r["evidence_level"] for r in result["trace"]], ["A","B","C","D"])
        self.assertEqual([r["input_kind"] for r in result["trace"]],
                         ["canon_recorded","canon_derived","canon_unresolved","canon_unresolved"])
        self.assertEqual(result["trace"][1]["derivation"], "合成计算前提")
        self.assertEqual(result["trace"][1]["snapshot_id"], references[1]["snapshot_id"])
        self.assertEqual(result["attributes"][1]["evidence_steps"], [2])
        self.assertEqual({r["source_id"] for r in result["trace"]}, {candidate["source"]["id"]})
        strength_id = references[0]["attribute_id"]
        profession = candidate["professions"][0]["id"]
        plan = {"revision":0,"stages":[{"stage_key":"starter","name":"测试职阶","max_level":1,
                "growth":[{"level":1,"attribute_id":strength_id,"amount":5}]}],"transitions":[]}
        self.assertEqual(self.client.put(f"/api/professions/{profession}/mechanics",json=plan).status_code, 200)
        growth = "/api/characters/canon_han_xiao/growth"
        state = self.client.get(growth).json()
        joined = self.client.post(growth,json={"kind":"profession_acquired","chapter":234,
            "expected_growth_revision":state["revision"],"expected_epoch":state["epoch"],
            "role":"main","definition_id":profession,"stage_key":"starter"})
        self.assertEqual(joined.status_code, 201, joined.text)
        self.assertEqual(self.calculate(snapshot_inputs=[references[0]]).json()["attributes"][0]["value"], 83)
        manual = self.calculate(base=[{"attribute_id":strength_id,"status":"known","value":83}])
        self.assertEqual(manual.json()["attributes"][0]["value"], 88)
        forged = {"attribute_id":references[1]["attribute_id"],"source_id":candidate["source"]["id"],
                  "status":"known","evidence_level":"A","value":4245}
        self.assertEqual(self.calculate(base=[forged]).status_code, 400)
        self.assertEqual(self.calculate(snapshot_inputs=[dict(references[1],evidence_level="A")]).status_code, 422)

    def test_verified_non_primary_sources_cannot_support_canon_derivation(self):
        original = self.batch["records"][0]
        for chapter, source_type in enumerate(("fan_work", "manual_research", "derived"), start=240):
            with self.subTest(source_type=source_type):
                candidate = deepcopy(original)
                candidate["data_id"] = "test_" + source_type
                candidate["source"].update(id="source_" + source_type, chapter=chapter,
                                           source_type=source_type, verification_status="verified")
                candidate["snapshot"]["chapter"] = chapter
                stamina = next(row for row in candidate["snapshot"]["attributes"] if row["attribute_id"] == "stamina")
                stamina.update(status="derived", evidence_level="B", derivation="合成推导说明")
                self.assertTrue(self.submit({"records":[candidate]}, commit=True)["committed"])
                reference = self.snapshot_reference("stamina", chapter=chapter, component="maximum_value")
                response = self.calculate(snapshot_inputs=[reference])
                self.assertEqual(response.status_code, 400, response.text)
                self.assertIn("缺少可核验的原著或官方依据", response.json()["detail"])

    def test_verified_official_source_supports_canon_derivation_and_recorded_value(self):
        candidate = self.batch["records"][0]
        candidate["source"].update(source_type="official_material", verification_status="verified")
        stamina = next(row for row in candidate["snapshot"]["attributes"] if row["attribute_id"] == "stamina")
        stamina.update(status="derived", evidence_level="B", derivation="合成推导说明")
        self.assertTrue(self.submit(commit=True)["committed"])
        response = self.calculate(snapshot_inputs=[self.snapshot_reference("strength"),
                                                    self.snapshot_reference("stamina", component="maximum_value")])
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([(row["input_kind"], row["after"]) for row in response.json()["trace"]],
                         [("canon_recorded", 83), ("canon_derived", 4245)])

    def test_b_grade_without_derivation_is_rejected(self):
        candidate = self.batch["records"][0]
        candidate["source"]["verification_status"] = "verified"
        stamina = next(row for row in candidate["snapshot"]["attributes"] if row["attribute_id"] == "stamina")
        stamina.update(status="derived", evidence_level="B")
        preview = self.submit()
        self.assertEqual(preview["counts"]["invalid"], 1)
        self.assertIn("推导说明", preview["records"][0]["errors"][0]["msg"])
        stamina["derivation"] = "合成推导说明"
        self.assertTrue(self.submit(commit=True)["committed"])
        reference = self.snapshot_reference("stamina", component="maximum_value")
        with closing(storage.connect(self.db)) as conn, conn:
            conn.execute("UPDATE snapshot_attribute_values SET derivation=NULL WHERE snapshot_id=? AND attribute_id=?",
                         (reference["snapshot_id"], reference["attribute_id"]))
        self.assertEqual(self.calculate(snapshot_inputs=[reference]).status_code, 400)

    def test_unverified_and_conflict_inputs_blocked(self):
        self.assertTrue(self.submit(commit=True)["committed"])
        reference = self.snapshot_reference("strength")
        self.assertEqual(self.calculate(snapshot_inputs=[reference]).status_code, 400)

        # Model a conflicting observation loaded from an older saved archive.
        with closing(storage.connect(self.db)) as conn, conn:
            row = conn.execute("SELECT state_json FROM character_snapshot_context").fetchone()
            context = json.loads(row["state_json"])
            context["canon"]["source"]["verification_status"] = "verified"
            context["canon"]["snapshot"]["attributes"][0].update(status="unknown", evidence_level="E", value=None)
            conn.execute("UPDATE character_snapshot_context SET state_json=?", (json.dumps(context),))
            conn.execute("UPDATE source_references SET notes=json_set(notes, '$.canon_evidence.verification_status', 'verified')")
            conn.execute("UPDATE snapshot_attribute_values SET evidence_level='E',status='unknown',value=NULL WHERE attribute_id=?",
                         (reference["attribute_id"],))
        response = self.calculate(snapshot_inputs=[reference])
        self.assertEqual(response.status_code, 400)
        self.assertIn("冲突的字段", response.json()["detail"])

    def test_independent_sources_and_tampered_snapshot_rejected(self):
        first = self.batch["records"][0]
        first["source"]["verification_status"] = "verified"
        second = deepcopy(first)
        second["data_id"] = "other_card"
        second["source"].update(id="other_verified_source", chapter=234, source_type="novel_text")
        second["snapshot"]["chapter"] = 234
        self.assertTrue(self.submit({"records":[first,second]}, commit=True)["committed"])
        strength = self.snapshot_reference("strength")
        agility = self.snapshot_reference("agility", chapter=234)
        result = self.calculate(snapshot_inputs=[strength,agility])
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual([r["source_id"] for r in result.json()["trace"]],
                         [first["source"]["id"],second["source"]["id"]])
        self.assertEqual([r["chapter"] for r in result.json()["trace"]], [233,234])
        self.assertEqual(self.calculate(snapshot_inputs=[strength,strength]).status_code, 400)
        with closing(storage.connect(self.db)) as conn, conn:
            conn.execute("UPDATE snapshot_attribute_values SET value=99 WHERE snapshot_id=? AND attribute_id=?",
                         (strength["snapshot_id"], strength["attribute_id"]))
        response = self.calculate(snapshot_inputs=[strength])
        self.assertEqual(response.status_code, 400)
        self.assertIn("原始记录不一致", response.json()["detail"])

    def test_first_round_payload_and_stored_summary_are_compatible(self):
        candidate = self.batch["records"][0]
        source = candidate["source"]
        source["kind"] = "work_card"
        source["location"] = source.pop("source_locator")
        for key in ("source_type","verification_status","quote"):
            source.pop(key)
        self.assertTrue(self.submit(commit=True)["committed"])
        with closing(storage.connect(self.db)) as conn, conn:
            conn.execute("UPDATE source_references SET notes=?, quote=? WHERE id=?",
                         (json.dumps({"kind":"work_card","grade":"A"}),source["summary"],source["id"]))
            context = {"canon":candidate,"professions":[],"skills":[],"equipment":[]}
            conn.execute("UPDATE character_snapshot_context SET state_json=?", (json.dumps(context),))
        self.assertEqual(self.submit()["counts"]["duplicate"], 1)
        stored = self.client.get("/api/sources").json()[0]
        self.assertIsNone(stored["quote"])
        self.assertEqual(stored["canon_evidence"]["summary"], source["summary"])
        self.assertEqual(stored["canon_evidence"]["verification_status"], "unverified")

    def test_conflict_and_invalid_batch_write_nothing(self):
        self.submit(commit=True)
        conflict = deepcopy(self.batch["records"][0])
        conflict["snapshot"]["attributes"][0]["value"] = 84
        fresh = deepcopy(self.batch["records"][0])
        fresh.update(character_id="second_character", original_name="另一人物", data_id="other_record")
        invalid = deepcopy(fresh)
        invalid["snapshot"]["attributes"][0].update(status="unknown", value=0)
        report = self.submit({"records":[fresh, conflict, invalid]}, commit=True)
        self.assertFalse(report["committed"])
        self.assertEqual((report["counts"]["new"], report["counts"]["conflict"], report["counts"]["invalid"]), (1,1,1))
        self.assertEqual(report["records"][1]["existing"][0]["snapshot"]["attributes"][0]["value"], 83)
        self.assertEqual(self.client.get("/api/entities/second_character").status_code, 404)

    def test_atomic_rollback_and_unknown(self):
        row = self.batch["records"][0]["snapshot"]["attributes"][0]
        row.update(status="unknown", evidence_level="D", value=None)
        with patch.object(main, "check", side_effect=storage.StorageError("模拟提交前失败")):
            response = self.client.post("/api/canon/import?commit=true", json=self.batch)
            self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get("/api/entities").json(), [])
        self.assertEqual(self.client.get("/api/sources").json(), [])
        self.assertTrue(self.submit(commit=True)["committed"])
        path = "/api/characters/canon_han_xiao/snapshots"
        sid = self.client.get(path).json()[0]["id"]
        snapshot = self.client.get(f"{path}/{sid}").json()
        self.assertTrue(any(row["status"]=="unknown" and row["value"] is None and row["evidence_level"]=="D"
                            for row in snapshot["attributes"]))


class CandidateRuleTests(unittest.TestCase):
    def test_vigor_supported_thresholds_and_missing_rewards(self):
        rules = VigorRules.model_validate_json((FIXTURES/"vigor-233.json").read_text(encoding="utf8"))
        self.assertEqual([tier.threshold for tier in rules.tiers], [10,50,100,200,400,1000,1800])
        for current, level in [(9,0),(10,1),(1799,6),(1800,7),(1900,7),(10000,7)]:
            self.assertEqual(rules.evaluate(current,233)["highest_documented_level"],level)
        result = rules.evaluate(1900,233)
        self.assertIsNone(result["totals"])
        self.assertEqual(result["missing_levels"], list(range(1,8)))
        self.assertEqual(list(rules.expected_totals.values()), [25,33,34,36,1520,33,33])
        with self.assertRaises(ValueError):
            rules.evaluate(1900,234)

    def test_synthetic_rewards_sum_once(self):
        rules = VigorRules(version="test", cutoff_chapter=233, expected_totals={}, percent_terms=[],
                           unresolved_terms=[], tiers=[
                               {"level":1,"threshold":10,"rewards":{"力量":2,"机械质量":3}},
                               {"level":2,"threshold":50,"rewards":{"力量":4,"机械威力":1}},
                           ])
        self.assertEqual(rules.evaluate(10,233)["totals"], {"力量":2,"机械质量":3})
        self.assertEqual(rules.evaluate(50,233)["totals"], {"力量":6,"机械质量":3,"机械威力":1})


class EvidenceCsvTests(unittest.TestCase):
    def test_csv_width_and_quoted_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            source, output, isolated = (Path(directory)/n for n in ("evidence.csv","ok.csv","quarantine.json"))
            header = ["data_id", "chapter", "location", "summary", "grade"]+[f"f{i}" for i in range(10)]
            row = ["good", "第233章", "作品卡", '引号"、逗号,及\n换行', "A"]+[""]*10
            with source.open("w", encoding="utf8", newline="") as stream:
                csv.writer(stream).writerows([header, row, ["short14"]+row[1:-1], ["short13"]+row[1:-2]])
            original = source.read_bytes()
            audit(source,output,isolated,chapter="chapter",location="location",summary="summary",grade="grade")
            self.assertEqual(source.read_bytes(), original)
            with output.open(encoding="utf-8-sig",newline="") as stream:
                self.assertEqual(list(csv.reader(stream)), [header,row])
            self.assertEqual([row["columns"] for row in json.loads(isolated.read_text(encoding="utf8"))["quarantine"]],[14,13])
