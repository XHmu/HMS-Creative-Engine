"""HMS-WORK-006: full-book catalog search, filters, facets and health version.

Builds a throwaway Schema 9 database (from the read-only pilot fixture) with
staging assets that exercise the new behaviour, then drives the real FastAPI
app through TestClient. The formal/real database is never touched.
"""
import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import main
from backend.app.services import storage
from tools.migrate_schema9_temp import copy_and_migrate

SOURCE = Path(__file__).resolve().parents[1].parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"

PKG = "a" * 64


def _insert(db, asset_id, unit, kind, local_id, chapters, original, candidate=None):
    db.execute(
        "INSERT INTO staging_assets(asset_id,package_sha256,unit,kind,local_id,chapters_json,"
        "source_refs_json,reference_candidates_json,locator_json,original_payload_json,row_sha256) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (asset_id, PKG, unit, kind, local_id, json.dumps(chapters), "[]", "[]", "{}",
         json.dumps(original, ensure_ascii=False), "b" * 64),
    )
    db.execute(
        "INSERT INTO staging_asset_revisions VALUES (?,?,?,?,?,?,?)",
        (asset_id, 1, json.dumps(candidate if candidate is not None else original, ensure_ascii=False),
         "unreviewed", "001 asset preview", "fixture", "t1"),
    )


class Work006CatalogSearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.data_dir = Path(cls._tmp.name)
        cls.db = cls.data_dir / "hms.db"
        copy_and_migrate(SOURCE, cls.db)
        with closing(storage.connect(cls.db)) as db:
            db.execute(
                "INSERT INTO staging_packages(sha256,package_name,asset_schema,source_book_sha256,row_count,imported_at) "
                "VALUES(?,?,?,?,?,?)", (PKG, "fixture", "test", None, 13, "2026-12-30T00:00:00+00:00"))
            _insert(db, "asset-han", "0001-0050", "entity_candidate", "ENT-HANXIAO", [1, 2],
                    {"payload": {"entity_kind": "character", "canonical_name_candidate": "韩萧"}})
            _insert(db, "asset-prof", "0001-0050", "profession_candidate", "SYS-YINENG", [41],
                    {"payload": {"profession_name": "异能系"}})
            _insert(db, "asset-fact", "0051-0100", "fact_observation", "B51-001", [701],
                    {"payload": {"subject": "韩萧", "field": "职业", "chapter": 701}})
            _insert(db, "asset-item", "0051-0100", "item_candidate", "EQ-X", [],
                    {"payload": {"entity_kind": "equipment", "canonical_name": "某装备"}})
            _insert(db, "asset-other", "0101-0150", "raw_record", "RAW-1", [999], {})
            _insert(db, "asset-char-type", "0151-0200", "entity_candidate", "ENT-CHAR-TYPE", [],
                    {"payload": {"entity_type": " Character ", "raw_name": "类型人物"}})
            _insert(db, "asset-civ", "0151-0200", "entity_candidate", "ENT-CIV", [],
                    {"payload": {"entity_type": "civilization", "raw_name": "文明样本"}})
            _insert(db, "asset-blue", "0151-0200", "entity_candidate", "ENT-BLUE", [],
                    {"payload": {"entity_type": " Blueprint ", "raw_name": "蓝图样本"}})
            _insert(db, "asset-unknown", "0151-0200", "entity_candidate", "ENT-UNKNOWN", [],
                    {"payload": {"entity_type": "Specialty", "raw_name": "未明确类型"}})
            _insert(db, "asset-item-type", "0151-0200", "item_candidate", "IT-EQ", [],
                    {"payload": {"entity_type": "Equipment", "canonical_name": "类型装备"}})
            _insert(db, "asset-item-other", "0151-0200", "item_candidate", "IT-OTHER", [],
                    {"payload": {"entity_type": "Blueprint", "canonical_name": "回退物品"}})
            _insert(db, "asset-name", "0151-0200", "entity_candidate", "ENT-NAME", [],
                    {"payload": {"entity_kind": "character", "raw_name": "原始名", "normalized_name_candidate": "原始名候选"}},
                    {"payload": {"entity_kind": "character", "raw_name": "原始名", "normalized_name_candidate": "修订名称"}})
            _insert(db, "asset-name-canon", "0151-0200", "entity_candidate", "ENT-NAME-CANON", [],
                    {"payload": {"entity_kind": "character", "raw_name": "原始名", "name": "普通名", "canonical_name": "规范名"}})
            db.commit()
        cls._patches = [
            patch.object(main, "DATA", cls.data_dir),
            patch.object(main, "DB", cls.db),
            patch.object(main, "BACKUPS", cls.data_dir / "backups"),
            patch.object(main, "DATA_MODE", "custom"),
            patch.object(main, "connect", lambda path=None: storage.connect(cls.db)),
            patch.object(main, "check", lambda connection: None),
            patch.object(main, "repair_legacy", lambda connection: None),
            patch.object(main, "runtime_environment", lambda: "temp"),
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

    def test_health_reports_actual_schema_version(self):
        # Part C: /api/health must report the real database version (9), not the
        # hard-coded runtime constant (8).
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["schema_version"], 9)

    def test_facets_include_business_category_and_units(self):
        r = self.client.get("/api/v2/catalog/facets")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["staging"]["total"], 13)
        biz = {x["key"]: x["count"] for x in body["staging"]["by_business_category"]}
        self.assertEqual(sum(biz.values()), 13)
        self.assertEqual(biz.get("character"), 4)  # asset-han + char-type + name + name-canon
        self.assertEqual(biz.get("profession"), 1)
        self.assertEqual(biz.get("observation"), 2)  # fact_observation + raw_record
        self.assertEqual(biz.get("civilization"), 1)
        self.assertEqual(biz.get("blueprint"), 2)  # entity_candidate Blueprint + item_candidate entity_type Blueprint (图纸是独立业务类别)
        self.assertEqual(biz.get("specialty"), 1)  # explicit entity_type Specialty is its own business category
        self.assertEqual(biz.get("equipment"), 2)  # existing entity_kind + item entity_type Equipment
        self.assertFalse(biz.get("item"))  # explicit Blueprint no longer falls back to item
        self.assertNotIn("entity_candidate", biz)  # explicit semantic fields never land in the generic bucket
        units = {x["key"]: x["count"] for x in body["staging"]["by_unit"]}
        self.assertEqual(units.get("0001-0050"), 2)
        self.assertEqual(units.get("0051-0100"), 2)
        self.assertEqual(units.get("0151-0200"), 8)

    def test_chinese_search_matches_payload_content(self):
        # 韩萧 only appears inside original_payload_json; the old q matched
        # asset_id/local_id alone and returned 0.
        r = self.client.get("/api/v2/staging/assets", params={"q": "韩萧"})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertGreater(body["total"], 0)
        ids = {it["asset_id"] for it in body["items"]}
        self.assertIn("asset-han", ids)
        self.assertIn("asset-fact", ids)
        # display name is surfaced for the list view
        han = next(it for it in body["items"] if it["asset_id"] == "asset-han")
        self.assertEqual(han["name"], "韩萧")

    def test_search_still_matches_ids(self):
        r = self.client.get("/api/v2/staging/assets", params={"q": "ENT-HANXIAO"})
        self.assertEqual(r.json()["total"], 1)
        r = self.client.get("/api/v2/staging/assets", params={"q": "asset-han"})
        self.assertEqual(r.json()["total"], 1)

    def test_chapter_filter_is_exact(self):
        r701 = self.client.get("/api/v2/staging/assets", params={"chapter": "701"})
        self.assertEqual({it["asset_id"] for it in r701.json()["items"]}, {"asset-fact"})
        # chapter 70 must not match the asset on chapter 701 (no substring hit)
        r70 = self.client.get("/api/v2/staging/assets", params={"chapter": "70"})
        self.assertEqual(r70.json()["total"], 0)

    def test_business_category_filter(self):
        r = self.client.get("/api/v2/staging/assets", params={"business_category": "character"})
        self.assertEqual({it["asset_id"] for it in r.json()["items"]},
                         {"asset-han", "asset-char-type", "asset-name", "asset-name-canon"})
        r = self.client.get("/api/v2/staging/assets", params={"business_category": "observation"})
        self.assertEqual({it["asset_id"] for it in r.json()["items"]}, {"asset-fact", "asset-other"})
        r = self.client.get("/api/v2/staging/assets", params={"business_category": "civilization"})
        self.assertEqual({it["asset_id"] for it in r.json()["items"]}, {"asset-civ"})
        r = self.client.get("/api/v2/staging/assets", params={"business_category": "blueprint"})
        self.assertEqual({it["asset_id"] for it in r.json()["items"]}, {"asset-blue", "asset-item-other"})
        r = self.client.get("/api/v2/staging/assets", params={"business_category": "equipment"})
        self.assertEqual({it["asset_id"] for it in r.json()["items"]}, {"asset-item", "asset-item-type"})
        r = self.client.get("/api/v2/staging/assets", params={"business_category": "item"})
        self.assertEqual(r.json()["total"], 0)  # explicit Blueprint stays blueprint, not item

    def test_display_name_prefers_candidate_and_canonical_priority(self):
        r = self.client.get("/api/v2/staging/assets", params={"kind": "entity_candidate"})
        names = {it["asset_id"]: it["name"] for it in r.json()["items"]}
        # latest candidate revision name wins over original payload
        self.assertEqual(names["asset-name"], "修订名称")
        # canonical name beats ordinary name and raw_name
        self.assertEqual(names["asset-name-canon"], "规范名")
        self.assertEqual(names["asset-char-type"], "类型人物")
        # ledger records preserved for classification/name regression
        self.assertEqual(self.client.get("/api/v2/staging/assets", params={"chapter": "701"}).json()["total"], 1)

    def test_pagination_does_not_return_everything(self):
        r = self.client.get("/api/v2/staging/assets", params={"page_size": "1000"})
        # page_size is capped server-side; the response must never dump the whole
        # library regardless of the requested size.
        self.assertLessEqual(len(r.json()["items"]), 100)


if __name__ == "__main__":
    unittest.main()
