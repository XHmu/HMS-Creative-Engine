"""Real HTTP tests for phase-005 decision codes and mapping blockers.

Drives the real FastAPI app through TestClient over a throwaway Schema 9 DB.
Covers the new read-only outputs of GET /api/v2/staging/promotion-preview:
mapping_registry, decision_codes / review_decision, missing_kind_mapping,
unmapped_field, multiple_confirmed_targets, source_evidence_unrelatable, and
strict non-interchangeability of needs_more_evidence vs blocked.
"""
import hashlib
import json
import sqlite3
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


def _asset(db, pkg, aid, unit, kind, lid, orig, srefs):
    db.execute(
        "INSERT INTO staging_assets(asset_id,package_sha256,unit,kind,local_id,chapters_json,"
        "source_refs_json,reference_candidates_json,locator_json,original_payload_json,row_sha256) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (aid, pkg, unit, kind, lid, "[]", json.dumps(srefs, ensure_ascii=False), "[]", "{}",
         json.dumps(orig, ensure_ascii=False), "c" * 64))


def _rev(db, aid, rev, cand, disp, reason):
    db.execute(
        "INSERT INTO staging_asset_revisions(asset_id,revision,candidate_json,disposition,reason,edited_by,edited_at) "
        "VALUES(?,?,?,?,?,?,?)",
        (aid, rev, json.dumps(cand, ensure_ascii=False), disp, reason, "fixture", "2026-12-31T00:00:00+00:00"))


def _resolve(db, aid, target, position=0):
    db.execute(
        "INSERT INTO staging_entity_resolutions(asset_id,revision,role,position,original_label,target_entity_id,status,reason) "
        "VALUES(?,?,?,?,?,?,?,?)", (aid, 1, "primary", position, aid, target, "confirmed", "match"))


class PromotionBlockingHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.data_dir = Path(cls._tmp.name)
        cls.db = cls.data_dir / "hms.db"
        copy_and_migrate(SOURCE, cls.db)
        with closing(sqlite3.connect(cls.db)) as db:
            cls.entity_id = db.execute("SELECT id FROM entities ORDER BY id LIMIT 1").fetchone()[0]
            cls.entity2 = db.execute("SELECT id FROM entities ORDER BY id LIMIT 1 OFFSET 1").fetchone()[0]
            cls.source_id = db.execute("SELECT id FROM source_references ORDER BY id LIMIT 1").fetchone()[0]
            pkg = "f" * 64
            db.execute("INSERT INTO staging_packages(sha256,package_name,asset_schema,source_book_sha256,row_count,imported_at) VALUES(?,?,?,?,?,?)",
                       (pkg, "block-http", "test", None, 6, "2026-12-31T00:00:00+00:00"))
            _asset(db, pkg, "char-ready", "b", "character", "lr", {"name": "甲"}, [{"source_id": cls.source_id}])
            _rev(db, "char-ready", 1, {"name": "甲", "gender": "女"}, "accepted", "ok"); _resolve(db, "char-ready", cls.entity_id)
            _asset(db, pkg, "char-unmapped", "b", "character", "lu", {"name": "乙"}, [{"source_id": cls.source_id}])
            _rev(db, "char-unmapped", 1, {"name": "乙", "weird": 1}, "accepted", "ok"); _resolve(db, "char-unmapped", cls.entity_id)
            _asset(db, pkg, "char-noev", "b", "character", "ln", {"name": "丙"}, [])
            _rev(db, "char-noev", 1, {"name": "丙", "gender": "男"}, "accepted", "ok"); _resolve(db, "char-noev", cls.entity_id)
            _asset(db, pkg, "char-multi", "b", "character", "lm", {"name": "丁"}, [{"source_id": cls.source_id}])
            _rev(db, "char-multi", 1, {"name": "丁"}, "accepted", "ok")
            _resolve(db, "char-multi", cls.entity_id, 0); _resolve(db, "char-multi", cls.entity2, 1)
            _asset(db, pkg, "cand-kind", "b", "candidate", "lc", {"name": "戊"}, [{"source_id": cls.source_id}])
            _rev(db, "cand-kind", 1, {"name": "戊"}, "accepted", "ok")
            db.commit()
        cls._patches = [
            patch.object(main, "DATA", cls.data_dir), patch.object(main, "DB", cls.db),
            patch.object(main, "BACKUPS", cls.data_dir / "backups"), patch.object(main, "DATA_MODE", "custom"),
            patch.object(main, "connect", lambda path=None: storage.connect(cls.db)),
            patch.object(main, "check", lambda connection: None), patch.object(main, "repair_legacy", lambda connection: None),
        ]
        for p in cls._patches: p.start()
        cls.client = TestClient(main.app); cls.client.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        for p in cls._patches: p.stop()
        cls._tmp.cleanup()

    def _get(self, aids):
        return self.client.get("/api/v2/staging/promotion-preview", params={"asset_ids": aids}).json()

    def _row(self, body, aid):
        return next(it for it in body["items"] if it["asset_id"] == aid)

    def test_registry_metadata_in_response(self):
        body = self._get("char-ready")
        self.assertEqual(body["mapping_registry"]["version"], "1.3.0")
        self.assertEqual(body["mapping_registry"]["id"], "hms-staging-to-formal-mapping")
        self.assertEqual(body["mapping_registry"]["kinds_enabled"], 4)
        self.assertTrue(body["mapping_registry"]["loaded"])

    def test_ready_candidate(self):
        it = self._row(self._get("char-ready"), "char-ready")
        self.assertEqual(it["review_decision"], "ready")
        self.assertEqual(it["decision_codes"], [])
        self.assertTrue(it["mapping"]["defined"])
        self.assertEqual(it["mapping"]["entity_type"], "character")
        self.assertEqual(it["target_entity"]["match"], "exact_single")
        self.assertTrue(it["diff"]["available"])
        # backward-compatible keys still present
        for key in ("eligible", "blockers", "formal_tables", "original_payload_summary", "candidate"):
            self.assertIn(key, it)

    def test_unmapped_field_blocked(self):
        it = self._row(self._get("char-unmapped"), "char-unmapped")
        self.assertEqual(it["review_decision"], "blocked")
        self.assertIn("unmapped_field", [b["code"] for b in it["blockers"]])
        self.assertEqual(it["mapping"]["unmapped_fields"], ["weird"])
        self.assertEqual(it["unmapped_fields"], ["weird"])

    def test_needs_more_evidence_only(self):
        it = self._row(self._get("char-noev"), "char-noev")
        self.assertEqual(it["review_decision"], "needs_more_evidence")
        self.assertEqual(it["decision_codes"], ["needs_more_evidence"])
        self.assertNotIn("blocked", it["decision_codes"])

    def test_multiple_targets_blocked(self):
        it = self._row(self._get("char-multi"), "char-multi")
        self.assertEqual(it["review_decision"], "blocked")
        self.assertIn("multiple_confirmed_targets", [b["code"] for b in it["blockers"]])

    def test_missing_kind_mapping_blocked(self):
        it = self._row(self._get("cand-kind"), "cand-kind")
        self.assertEqual(it["review_decision"], "blocked")
        codes = [b["code"] for b in it["blockers"]]
        self.assertIn("missing_kind_mapping", codes)
        self.assertNotIn("needs_more_evidence", it["decision_codes"])
        self.assertFalse(it["mapping"]["defined"])
        self.assertEqual(it["formal_tables"]["kind_specific"], [])

    def test_decision_summary_counts(self):
        body = self._get("char-ready,char-unmapped,char-noev,char-multi,cand-kind")
        d = body["summary"]["decision"]
        self.assertEqual(d["ready"], 1)
        self.assertEqual(d["needs_more_evidence"], 1)
        self.assertEqual(d["blocked"], 3)

    def test_readonly_no_mutation(self):
        with closing(sqlite3.connect(self.db)) as db:
            before = {"revs": db.execute("SELECT count(*) FROM staging_asset_revisions").fetchone()[0],
                      "payload": db.execute("SELECT original_payload_json FROM staging_assets WHERE asset_id='char-ready'").fetchone()[0]}
        sha = hashlib.sha256(self.db.read_bytes()).hexdigest()
        for _ in range(3):
            self._get("char-ready,char-unmapped")
        self.assertEqual(hashlib.sha256(self.db.read_bytes()).hexdigest(), sha)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM staging_asset_revisions").fetchone()[0], before["revs"])
            self.assertEqual(db.execute("SELECT original_payload_json FROM staging_assets WHERE asset_id='char-ready'").fetchone()[0], before["payload"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
