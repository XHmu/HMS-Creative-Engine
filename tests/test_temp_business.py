"""Targeted tests for A1~A4 temporary definition-business normalization.

Uses a throwaway Schema 9 copy (never the formal or reserved audit database)
and the real FastAPI TestClient so the mapping contract, source resolution,
idempotency, candidate status and query surfaces are exercised together.
"""
import json
import os
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import main
from backend.app.services import storage, temp_business as tb
from tools.migrate_schema9_temp import copy_and_migrate

FIXTURE = Path(__file__).resolve().parents[1].parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"
PKG = "f" * 64
ROW_SHA = "a" * 64
EVID_SHA = "b" * 64


def _asset(c, aid, local_id, kind, payload, *, chapters=None, source_refs=None,
           reference_candidates=None, orig_payload=None, row_sha=ROW_SHA):
    chapters = chapters or []
    source_refs = source_refs or []
    reference_candidates = reference_candidates or []
    original = {
        "asset_id": aid, "local_id": local_id, "kind": kind, "unit": "unit-1",
        "chapters": chapters, "source_refs": source_refs,
        "reference_candidates": reference_candidates,
        "locator": {"source_row_sha256": row_sha},
        "payload": orig_payload if orig_payload is not None else payload,
    }
    c.execute(
        "INSERT INTO staging_assets(asset_id,package_sha256,unit,kind,local_id,chapters_json,"
        "source_refs_json,reference_candidates_json,locator_json,original_payload_json,row_sha256) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (aid, PKG, "unit-1", kind, local_id, json.dumps(chapters, ensure_ascii=False),
         json.dumps(source_refs, ensure_ascii=False),
         json.dumps(reference_candidates, ensure_ascii=False),
         json.dumps({"source_row_sha256": row_sha}, ensure_ascii=False),
         json.dumps(original, ensure_ascii=False), row_sha),
    )
    c.execute("INSERT INTO staging_asset_revisions(asset_id,revision,candidate_json,disposition,reason,"
              "edited_by,edited_at) VALUES(?,?,?,?,?,?,?)",
              (aid, 1, json.dumps(original, ensure_ascii=False), "unreviewed", None, "test", "t1"))


class TempBusinessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.data_dir = Path(cls._tmp.name)
        cls.db = cls.data_dir / "hms.db"
        copy_and_migrate(FIXTURE, cls.db)
        with closing(storage.connect(cls.db)) as c:
            cls.base_sources = c.execute("SELECT count(*) FROM source_references").fetchone()[0]
            cls.base_entities = c.execute("SELECT count(*) FROM entities").fetchone()[0]
            cls.base_character = c.execute("SELECT count(*) FROM entities WHERE entity_type='character'").fetchone()[0]
            c.execute("INSERT INTO staging_packages(sha256,package_name,asset_schema,source_book_sha256,"
                      "row_count,imported_at) VALUES(?,?,?,?,?,?)",
                      (PKG, "fixture", "test", None, 0, "2027-01-02T00:00:00+00:00"))
            # Evidence assets (unique local_id) referenced by definitions.
            _asset(c, "ev-1", "EV-001", "source_evidence",
                   {"evidence_id": "EV-001", "chapter_number": 12, "chapter_title": "第12章",
                    "source_title": "《超神机械师》第12章", "source_locator": "第12章",
                    "evidence_text": "证据文本"}, row_sha=EVID_SHA)
            _asset(c, "ev-2", "EV-002", "source_evidence",
                   {"evidence_id": "EV-002", "chapter_number": 20, "source_title": "《超神机械师》第20章"},
                   row_sha=EVID_SHA)
            # Definition assets covering the full fixed contract and pending cases.
            cases = [
                ("d-char", "L-CHAR", "entity_candidate", {"entity_kind": "character", "canonical_name": "人物甲"}),
                ("d-prof", "L-PROF", "profession_candidate", {"profession_name": "机械系"}),
                ("d-skill", "L-SKILL", "ability_candidate", {"entity_kind": "skill", "name": "普通技能"}),
                ("d-perk", "L-PERK", "entity_candidate", {"entity_kind": "specialty", "normalized_name_candidate": "专长甲"}),
                ("d-talent", "L-TALENT", "entity_candidate", {"entity_kind": "talent", "raw_name": "天赋甲"}),
                ("d-know", "L-KNOW", "ability_candidate", {"entity_kind": "profession_knowledge", "canonical_name_candidate": "职业知识甲"}),
                ("d-power", "L-POWER", "ability_candidate", {"entity_kind": "ability", "entity_name": "特殊能力甲"}),
                ("d-blue", "L-BLUE", "ability_candidate", {"entity_kind": "blueprint", "canonical_name": "图纸甲"}),
                ("d-equip", "L-EQUIP", "item_candidate", {"entity_kind": "equipment", "canonical_name": "同名装备", "quality": "灰"}),
                ("d-item", "L-ITEM", "entity_candidate", {"entity_kind": "item", "canonical_name": "普通物品"}),
                ("d-cons", "L-CONS", "item_candidate", {"entity_kind": "consumable", "canonical_name": "消耗品甲"}),
                ("d-mat", "L-MAT", "entity_candidate", {"entity_kind": "material", "canonical_name": "材料甲"}),
            ]
            # Same name, different type must stay independent.
            cases.append(("d-blue-same", "L-BLUE-SAME", "ability_candidate",
                          {"entity_kind": "blueprint", "canonical_name": "同名装备"}))
            for aid, lid, kind, payload in cases:
                _asset(c, aid, lid, kind, payload, chapters=[12],
                       source_refs=["EV-001"],
                       reference_candidates=[{"source_id": "EV-001", "target_asset_id": "ev-1",
                                              "status": "local_unique"}])
            # Pending: unsupported, ambiguous, unknown, missing name.
            _asset(c, "d-org", "L-ORG", "entity_candidate",
                   {"entity_kind": "organization", "canonical_name": "组织甲"})
            _asset(c, "d-amb", "L-AMB", "item_candidate",
                   {"entity_kind": "equipment/item", "canonical_name": "含糊甲"})
            _asset(c, "d-unk", "L-UNK", "entity_candidate",
                   {"entity_kind": "AB", "canonical_name": "占位甲"})
            _asset(c, "d-noname", "L-NONAME", "entity_candidate", {"entity_kind": "character"})
            # An explicit parent_profession_id reference to a mapped profession.
            _asset(c, "d-prof-child", "L-PROF-CHILD", "profession_candidate",
                   {"profession_name": "机械系进阶", "parent_profession_id": "L-PROF"})
            # Ambiguous source_ref must NOT be linked as valid evidence.
            _asset(c, "d-amb-src", "L-AMB-SRC", "entity_candidate",
                   {"entity_kind": "character", "canonical_name": "歧义来源人物"},
                   source_refs=["EV-002"],
                   reference_candidates=[{"source_id": "EV-002", "target_asset_id": None,
                                          "status": "missing_or_ambiguous"}])
            c.commit()
        cls._patches = [
            patch.object(main, "DATA", cls.data_dir),
            patch.object(main, "DB", cls.db),
            patch.object(main, "BACKUPS", cls.data_dir / "backups"),
            patch.object(main, "DATA_MODE", "custom"),
            patch.object(main, "connect", lambda path=None: storage.connect(cls.db)),
            patch.object(main, "check", lambda connection: None),
            patch.object(main, "repair_legacy", lambda connection: None),
            patch.dict(os.environ, {"HMS_ENVIRONMENT": "temp"}),
        ]
        for p in cls._patches:
            p.start()
        cls.client = TestClient(main.app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        for p in cls._patches:
            p.stop()
        cls._tmp.cleanup()

    def test_01_normalization_name_priority_and_contract(self):
        self.assertEqual(tb.pick_name({"profession_name": "职业名"}, {"canonical_name": "规范名"}), "职业名")
        self.assertEqual(tb.pick_name({"canonical_name_candidate": "规范候选"}, {}), "规范候选")
        self.assertEqual(tb.pick_name({"normalized_name_candidate": "归一候选"}, {}), "归一候选")
        self.assertEqual(tb.pick_name({"entity_name": "实体名"}, {}), "实体名")
        self.assertEqual(tb.pick_name({"ability_name": "能力名"}, {}), "能力名")
        self.assertEqual(tb.pick_name({"name": "名字"}, {}), "名字")
        self.assertEqual(tb.pick_name({"raw_name": "原始名"}, {}), "原始名")
        # Unsupported / ambiguous categories never coerce.
        self.assertEqual(tb.classify_category("entity_candidate", {"entity_kind": "organization"}),
                         (None, "unsupported_business_category"))
        self.assertEqual(tb.classify_category("item_candidate", {"entity_kind": "equipment/item"}),
                         (None, "ambiguous_business_category"))
        self.assertEqual(tb.classify_category("entity_candidate", {"entity_kind": "AB"}),
                         (None, "unknown_business_category"))
        self.assertEqual(tb.classify_category("entity_candidate", {}),
                         (None, "missing_business_semantics"))
        self.assertEqual(tb.classify_category("ability_candidate", {"entity_kind": "blueprint"}),
                         ("blueprint", None))
        self.assertEqual(tb.classify_category("profession_candidate", {}), ("profession", None))

    def test_02_materialize_idempotent_status_and_trace(self):
        first = self.client.post("/api/v2/temp-business/materialize")
        self.assertEqual(first.status_code, 200, first.text)
        s1 = first.json()
        second = self.client.post("/api/v2/temp-business/materialize")
        self.assertEqual(second.status_code, 200)
        s2 = second.json()
        self.assertEqual({k: v for k, v in s1.items() if k != "materialized_at"},
                         {k: v for k, v in s2.items() if k != "materialized_at"})
        self.assertEqual(s2["raw_candidate_assets"], 19)
        self.assertEqual(s2["mapped_business_records"], 10)
        self.assertEqual(s2["candidate_view_records"], 5)
        self.assertEqual(s2["temporary_entities"], 10)
        self.assertEqual(s2["pending_or_unmapped"], 4)
        self.assertEqual(s2["source_references"], self.base_sources + 2)
        self.assertEqual(s2["entity_sources"], 8)
        self.assertEqual(s2["entity_relations"], 1)
        self.assertEqual(s2["valid_associations"], 9)
        with closing(storage.connect(self.db)) as c:
            self.assertEqual(c.execute("SELECT count(*) FROM entities WHERE id LIKE 'cand_asset_%' AND canon_status='proposed'").fetchone()[0], 10)
            self.assertEqual(c.execute("SELECT count(*) FROM entity_context WHERE identity_status='candidate'").fetchone()[0], 10)
            self.assertEqual(c.execute("SELECT count(*) FROM entity_versions WHERE entity_id LIKE 'cand_asset_%'").fetchone()[0], 10)
            self.assertEqual(c.execute("SELECT count(*) FROM import_lineage WHERE target_kind='entity'").fetchone()[0], 10)
            amb = c.execute("SELECT id FROM entities WHERE name=?", ("歧义来源人物",)).fetchone()
            self.assertEqual(c.execute("SELECT count(*) FROM entity_sources WHERE entity_id=?", (amb["id"],)).fetchone()[0], 0)
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(c.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_03_contract_categories_and_no_formal_promotion(self):
        with closing(storage.connect(self.db)) as c:
            rows = {r["name"]: r for r in c.execute("SELECT id,name,entity_type,metadata FROM entities")}
            self.assertEqual(rows["同名装备"]["entity_type"], "equipment")
            self.assertEqual(rows["同名装备"]["id"], "cand_asset_d-equip")
            self.assertNotIn("图纸甲", rows)
            self.assertNotIn("消耗品甲", rows)
            self.assertNotIn("材料甲", rows)
            kinds = {r["entity_id"]: r["ability_kind"] for r in c.execute("SELECT * FROM ability_definition_context")}
            self.assertEqual(kinds[rows["普通技能"]["id"]], "skill")
            self.assertEqual(kinds[rows["专长甲"]["id"]], "perk")
            self.assertEqual(kinds[rows["天赋甲"]["id"]], "talent")
            self.assertEqual(kinds[rows["职业知识甲"]["id"]], "knowledge")
            self.assertEqual(kinds[rows["特殊能力甲"]["id"]], "power")
            items = {r["entity_id"]: r["item_kind"] for r in c.execute("SELECT * FROM item_definition_context")}
            self.assertEqual(items[rows["同名装备"]["id"]], "equipment")
            # Blueprint / item / consumable / material stay in the read-only view.
            view = self.client.get("/api/v2/temp-business/candidate-view?limit=50").json()
            by_name = {x["name"]: x for x in view["items"]}
            self.assertEqual(view["total"], 5)
            self.assertEqual(by_name["图纸甲"]["business_category"], "blueprint")
            self.assertEqual(by_name["同名装备"]["business_category"], "blueprint")
            self.assertEqual(by_name["消耗品甲"]["item_kind"], "consumable")
            self.assertEqual(by_name["材料甲"]["item_kind"], "material")
            self.assertEqual(by_name["普通物品"]["item_kind"], "other")
            self.assertTrue(view["read_only"])

    def test_04_query_surfaces_and_pending(self):
        r = self.client.get("/api/v2/entities?business_category=blueprint&limit=50")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["total"], 0)
        r = self.client.get("/api/entities?business_category=specialty")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()), 1)
        self.assertEqual(r.json()[0]["business_category"], "specialty")
        r = self.client.get("/api/v2/catalog/facets")
        self.assertEqual(r.status_code, 200)
        cats = {x["key"]: x["count"] for x in r.json()["entities"]["by_business_category"]}
        self.assertEqual(cats["character"], self.base_character + 2)
        self.assertNotIn("blueprint", cats)
        r = self.client.get("/api/v2/temp-business/pending")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["total"], 4)
        reasons = {x["pending_reason"] for x in r.json()["items"]}
        self.assertEqual(reasons, {"unsupported_business_category", "ambiguous_business_category",
                                   "unknown_business_category", "missing_name"})
        r = self.client.get("/api/v2/temp-business/status")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["temporary_entities"], 10)

    def test_05_baseline_contract_replaces_temporary_repair(self):
        """Authoritative cand_ baseline contract: drop invalid stubs, backfill
        dedicated type table + v1 snapshot, normalize candidate attribute category."""
        with closing(storage.connect(self.db)) as c, c:
            c.execute("INSERT INTO entities(id,entity_type,name,source_type,canon_status,status,"
                      "current_version,metadata,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                      ("cand_asset_legacy_item", "item", "旧非法桩", "fanmade", "proposed",
                       "active", 1, "{}", "2027-01-02T00:00:00+00:00", "2027-01-02T00:00:00+00:00"))
            c.execute("INSERT INTO entity_context(entity_id,continuity_id,identity_status,created_at)"
                      " VALUES(?,?,?,?)", ("cand_asset_legacy_item", tb.CONTINUITY_ID, "candidate",
                                          "2027-01-02T00:00:00+00:00"))
            c.execute("INSERT INTO attribute_definitions(id,key,name,category,data_type,default_value)"
                      " VALUES(?,?,?,?,?,?)", ("attr_cand_test", "cand_test", "候选属性", "attribute",
                                              "number", "0"))
            c.execute("DELETE FROM ability_definition_context WHERE entity_id=?", ("cand_asset_d-skill",))
            c.execute("DELETE FROM skills WHERE entity_id=?", ("cand_asset_d-skill",))
            c.execute("DELETE FROM entity_versions WHERE entity_id=?", ("cand_asset_d-skill",))
            res1 = tb.normalize_candidate_baselines(c)
            self.assertEqual(res1["invalid_candidate_stubs_removed"], 1)
            self.assertEqual(res1["attribute_categories_normalized"], 1)
            self.assertGreater(res1["candidate_baselines_ensured"], 0)
            res2 = tb.normalize_candidate_baselines(c)
            self.assertEqual(res2["invalid_candidate_stubs_removed"], 0)
            self.assertEqual(res2["attribute_categories_normalized"], 0)
            self.assertEqual(c.execute("SELECT 1 FROM entities WHERE id=?",
                                       ("cand_asset_legacy_item",)).fetchone(), None)
            self.assertEqual(c.execute("SELECT category FROM attribute_definitions WHERE id=?",
                                       ("attr_cand_test",)).fetchone()[0], "base")
            self.assertEqual(c.execute("SELECT max(version_number) FROM entity_versions WHERE entity_id=?",
                                       ("cand_asset_d-skill",)).fetchone()[0], 1)
            self.assertIsNotNone(c.execute("SELECT 1 FROM skills WHERE entity_id=?",
                                           ("cand_asset_d-skill",)).fetchone())
            self.assertEqual(c.execute("SELECT canon_status FROM entities WHERE id=?",
                                       ("cand_asset_d-skill",)).fetchone()[0], "proposed")
            self.assertEqual(c.execute("SELECT identity_status FROM entity_context WHERE entity_id=?",
                                       ("cand_asset_d-skill",)).fetchone()[0], "candidate")
            self.assertEqual(c.execute("PRAGMA foreign_key_check").fetchall(), [])
        # Task B mapping delegates to the same contract and stays idempotent.
        from backend.app.services import candidate_character_mapping as ccm
        with closing(storage.connect(self.db)) as c, c:
            stats1 = ccm.run_mapping(c)
        with closing(storage.connect(self.db)) as c, c:
            stats2 = ccm.run_mapping(c)
        self.assertEqual(stats1["db_counts"]["fk_violations"], 0)
        self.assertEqual(stats2["db_counts"], stats1["db_counts"])

    def test_06_formal_environment_blocked(self):
        with patch.dict(os.environ, {"HMS_ENVIRONMENT": "formal"}):
            r = self.client.post("/api/v2/temp-business/materialize")
        self.assertEqual(r.status_code, 403)


if __name__ == "__main__":
    unittest.main()
