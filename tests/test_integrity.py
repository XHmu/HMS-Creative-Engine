"""0.4.1 integrity regressions. All application state lives under TemporaryDirectory."""
from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import main
from backend.app.services import storage


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        data = Path(self.enterContext(tempfile.TemporaryDirectory()))
        db = data / "hms.db"
        self.enterContext(patch.multiple(main, DATA=data, DB=db, BACKUPS=data/"backups",
                                         DATA_MODE="custom", connect=lambda path=db: storage.connect(path)))
        self.client = self.enterContext(TestClient(main.app))
        self.assertEqual(Path(self.client.get("/api/health").json()["data_dir"]), data)
        for key, kind in (("gear", "equipment"), ("skill", "skill"), ("job", "profession"), ("person", "character")):
            self.person = self.post("/api/entities", id=key, entity_type=kind, name=key)
        self.url = "/api/characters/person/"
        self.a, self.b, self.z = [
            self.post("/api/mechanics/attributes", key=k, name=k)["id"] for k in ("power", "luck", "zero")
        ]
        self.base = [dict(attribute_id=self.a, status="known", value=5),
                     dict(attribute_id=self.b, status="unknown"),
                     dict(attribute_id=self.z, status="explicit_zero", value=0)]
        self.effect = dict(phase="condition", attribute_id=self.a, operation="add", amount=2,
                           description="测试", rule_version="1", evidence_level="待核实")

    def post(self, path, error=False, **body):
        response = self.client.post(path, json=body)
        if error:
            self.assertEqual(response.status_code, 400, response.text)
        else:
            self.assertIn(response.status_code, (200, 201), response.text)
        return response.json()

    def event(self, kind, **fields):
        path = self.url+"growth"
        state = self.client.get(path).json()
        return self.post(path, kind=kind, chapter=5, expected_epoch=state["epoch"],
                         expected_growth_revision=state["revision"], **fields)

    def calculate(self, *effects, **options):
        return self.post(self.url+"calculate", base=self.base, effects=effects, **options)

    def test_unresolved_and_zero(self):
        self.event("skill_acquired", definition_id="skill", effect_ref="unknown")
        result = self.calculate()
        self.assertIn("待核实", result["notes"][0])
        self.assertEqual([x["value"] for x in result["attributes"]], [5, None, 0])

    def test_local_uncertainty_and_conversion(self):
        uncertain = dict(self.effect, phase="vigor", applies=None)
        convert = dict(self.effect, operation="convert", from_attribute_id=self.a, attribute_id=self.z)
        self.assertEqual(self.calculate(convert)["attributes"][2]["value"], 10)
        result = self.calculate(uncertain, convert)["attributes"]
        self.assertIsNone(result[0]["value"])
        self.assertIsNone(result[2]["value"])
        self.assertEqual(result[2]["known_subtotal"], 0)
        self.calculate(convert, convert, error=True)

    def test_stacking_and_removal(self):
        effects = []
        for _ in range(2):
            state = self.event("equipment_acquired", definition_id="gear", effect_ref="armor")
            key = state["events"][0]["after"]["id"]
            effects.append(dict(self.effect, phase="equipment", instance_id=key, effect_ref="armor"))
        self.assertEqual(self.calculate(*effects)["attributes"][0]["value"], 9)
        self.calculate(effects[0], dict(effects[0], description="改名"), error=True)
        self.event("equipment_removed", instance_id=key)
        self.calculate(effects[1], error=True)

    def test_instance_binding_and_expiry(self):
        state = self.event("skill_acquired", definition_id="skill", effect_ref="skill-v1")
        key = state["skills"][0]["id"]
        effect = dict(self.effect, phase="skill", effect_ref="skill-v1", instance_id=key)
        self.calculate(dict(effect, effect_ref="other"), error=True)
        self.calculate(dict(effect, instance_id=None), error=True)
        self.calculate(effect, effect, error=True)
        self.assertEqual(self.calculate(effect)["attributes"][0]["value"], 7)
        self.event("skill_removed", instance_id=key)
        self.calculate(effect, error=True)

    def test_distinct_targets_and_sources(self):
        state = self.event("equipment_acquired", definition_id="gear", effect_ref="armor")
        armor = dict(self.effect, phase="equipment", instance_id=state["equipment"][0]["id"],
                     effect_ref="armor")
        result = self.calculate(armor, dict(armor, attribute_id=self.z))
        self.assertEqual([row["value"] for row in result["attributes"]], [7, None, 2])
        self.calculate(armor, dict(armor, amount=3), error=True)

        effects = [dict(self.effect, source_id=self.post("/api/sources", title=title)["id"])
                   for title in ("来源一", "来源二")]
        self.assertEqual(self.calculate(*effects)["attributes"][0]["value"], 9)

    def test_secondary_compatibility_and_selection(self):
        for job, amount in (("job", 2), ("second", 3)):
            if job != "job":
                self.post("/api/entities", id=job, entity_type="profession", name=job)
            plan = dict(revision=0, stages=[dict(stage_key="root", name="起点", max_level=1,
                        growth=[dict(level=1, attribute_id=self.a, amount=amount)])], transitions=[])
            self.assertEqual(self.client.put(f"/api/professions/{job}/mechanics", json=plan).status_code, 200)
            state = self.event("profession_acquired", role="secondary", definition_id=job, stage_key="root")
        first, second = [row["id"] for row in state["professions"]]
        legacy = self.calculate()
        self.assertEqual(legacy["attributes"][0]["value"], 10)
        self.assertTrue(any("兼容旧请求" in note for note in legacy["notes"]))
        for ids, value in (([], 5), ([first], 7), ([second], 8), ([first, second], 10)):
            with self.subTest(ids=ids):
                result = self.calculate(confirmed_secondary_ids=ids)
                self.assertEqual(result["attributes"][0]["value"], value)
                self.assertFalse(any("兼容旧请求" in note for note in result["notes"]))
        self.calculate(confirmed_secondary_ids=["missing"], error=True)

    def test_pinned_roles_and_snapshot(self):
        plan = dict(revision=0, stages=[dict(stage_key="root", name="起点", max_level=2,
                    growth=[dict(level=i, attribute_id=self.a, amount=1) for i in (1, 2)])], transitions=[])
        url = "/api/professions/job/mechanics"
        self.assertEqual(self.client.put(url, json=plan).status_code, 200)
        for role in ("main", "secondary"):
            state = self.event("profession_acquired", role=role, definition_id="job", stage_key="root")
        self.event("profession_acquired", role="secondary", definition_id="job", stage_key="root", error=True)
        gear = self.event("equipment_acquired", definition_id="gear")["equipment"][0]["id"]
        snapshot = self.post(self.url+"snapshots", chapter=5, name="面板", total_level=30,
                             expected_version=self.person["current_version"], expected_revision=self.person["revision_token"],
                             attributes=[dict(attribute_id=self.a, status="known", value=80)])
        for job in state["professions"]:
            change = self.event("profession_level_up", instance_id=job["id"])["events"][0]
            self.assertEqual(change["before"]["path"][0]["level"], 1)
            self.assertEqual(change["after"]["path"][0]["level"], 2)
        self.event("equipment_removed", instance_id=gear)
        self.event("skill_acquired", definition_id="skill")
        self.assertEqual(self.client.put(url, json=dict(revision=1, stages=[], transitions=[])).status_code, 200)
        for ids, expected in (([], 7), ([state["professions"][1]["id"]], 9)):
            self.assertEqual(self.calculate(confirmed_secondary_ids=ids)["attributes"][0]["value"], expected)
        saved = self.client.get(self.url+"snapshots/"+snapshot["id"]).json()
        self.assertEqual(saved["total_level"], 30)
        self.assertEqual(saved["growth_context"], snapshot["growth_context"])
        self.assertEqual(len(saved["attributes"]), 1)
        self.assertEqual(saved["attributes"][0]["value"], 80)
        self.assertEqual(saved["attributes"][0]["status"], "known")

    def test_promotion_and_exclusive_route(self):
        stages = [dict(stage_key=k, name=k, max_level=1) for k in ("root", "next", "left", "right")]
        transitions = [
            dict(from_stage="root", to_stage="next", required_level=1),
            dict(from_stage="next", to_stage="left", required_level=1, choice_group="route"),
            dict(from_stage="next", to_stage="right", required_level=1, choice_group="route"),
            dict(from_stage="left", to_stage="right", required_level=1, choice_group="route"),
        ]
        response = self.client.put("/api/professions/job/mechanics", json=dict(
            revision=0, stages=stages, transitions=transitions))
        self.assertEqual(response.status_code, 200, response.text)
        state = self.event("profession_acquired", role="main", definition_id="job", stage_key="root")
        job = state["professions"][0]["id"]
        snapshot = self.post(self.url+"snapshots", chapter=5, name="晋升前",
                             expected_version=self.person["current_version"],
                             expected_revision=self.person["revision_token"])
        self.event("profession_stage_advancement", instance_id=job, stage_key="next")
        saved = self.client.get(self.url+"snapshots/"+snapshot["id"]).json()
        self.assertEqual(saved["growth_context"], snapshot["growth_context"])
        self.assertEqual(saved["attributes"], [])
        selected = self.event("profession_branch_selection", instance_id=job, stage_key="left")
        self.event("profession_branch_selection", instance_id=job, stage_key="right", error=True)
        self.assertEqual(self.client.get(self.url+"growth").json(), selected)

    def test_missing_event_state(self):
        event = self.event("manual_adjustment", after={"description":"原文"}, evidence="待核实")["events"][0]
        self.assertIsNone(event["before"])
        self.assertEqual(event["evidence"], "待核实")
        event = self.event("manual_adjustment", before={"description":"原文"})["events"][0]
        self.assertEqual(event["before"], {"description":"原文"})
        self.assertIsNone(event["after"])


class UpgradeTests(unittest.TestCase):
    def test_upgrade_and_rollback(self):
        for version, boundary in ((6, "character_snapshots"), (7, "character_professions")):
            with self.subTest(version=version), tempfile.TemporaryDirectory() as directory:
                data = Path(directory)
                db = data/"hms.db"
                with closing(storage.connect(db)) as conn, conn:
                    conn.executescript(main.SCHEMA.split("CREATE TABLE IF NOT EXISTS "+boundary, 1)[0])
                    conn.execute(f"PRAGMA user_version={version}")
                    conn.execute("INSERT INTO attribute_definitions(id,key,name) VALUES ('a','a','力量')")
                original = db.read_bytes()
                args = (db, data/"backups", main.SCHEMA, main.TABLES)
                with self.assertRaisesRegex(storage.StorageError, "模拟失败"):
                    storage.initialize(*args, repair=main.repair_legacy,
                                       validate=unittest.mock.Mock(side_effect=storage.StorageError("模拟失败")))
                self.assertEqual(original, db.read_bytes())
                backup = storage.initialize(*args, repair=main.repair_legacy, validate=main.check)
                self.assertIn("pre-upgrade", backup.name)
                with closing(storage.connect(backup, readonly=True)) as old:
                    self.assertEqual(storage.version(old), version)
                storage.stage_replace(*args, source=backup, repair=main.repair_legacy,
                                      validate=main.check, label="pre-restore")
                with closing(storage.connect(db, readonly=True)) as current:
                    storage.structural_check(current)
                    self.assertEqual(storage.version(current), 8)
                    self.assertEqual(current.execute("SELECT name FROM attribute_definitions WHERE id='a'").fetchone()[0], "力量")
