"""Real HTTP tests for the read-only staging→formal promotion preview.

Drives the real FastAPI app through TestClient over a throwaway Schema 9
database migrated from the read-only Schema 8 pilot fixture. Staging assets
with various dispositions / source refs / entity resolutions are inserted
directly (there is no v2 write API to create them). The formal/production
database is never touched.

Coverage (contract 模块A §7.1):
 1. eligibility gate (accepted+reason -> eligible; others -> review_status blocker;
    accepted with whitespace-only reason -> missing/accepted_reason_blank anomaly)
 2. CAS conflict (expected_revisions mismatch -> 409 + details.conflicts)
 3. source evidence missing / unresolvable -> source_evidence blocker
 4. schema incompatible (formal target not ready) -> blockers_global
 5. idempotent read-only (no new revision, row counts / mtime / size unchanged)
 6. original payload unchanged (sha256 stable, bytes identical)
 7. read-only proof (staging / entities counts and max revision unchanged)
 8. selection parameter validation (400/404/not_found)
 9. formal mode still readable (no write path)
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


def _insert_asset(db, pkg, aid, unit, kind, lid, orig, srefs, rcands):
    db.execute(
        "INSERT INTO staging_assets(asset_id,package_sha256,unit,kind,local_id,chapters_json,"
        "source_refs_json,reference_candidates_json,locator_json,original_payload_json,row_sha256) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (aid, pkg, unit, kind, lid, "[]", json.dumps(srefs, ensure_ascii=False),
         json.dumps(rcands, ensure_ascii=False), "{}", json.dumps(orig, ensure_ascii=False), "c" * 64))


def _insert_rev(db, aid, rev, cand, disp, reason, edited_by="fixture", edited_at="2026-12-31T00:00:00+00:00"):
    db.execute(
        "INSERT INTO staging_asset_revisions(asset_id,revision,candidate_json,disposition,reason,edited_by,edited_at) "
        "VALUES(?,?,?,?,?,?,?)",
        (aid, rev, json.dumps(cand, ensure_ascii=False), disp, reason, edited_by, edited_at))


class PromotionPreviewApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.data_dir = Path(cls._tmp.name)
        cls.db = cls.data_dir / "hms.db"
        copy_and_migrate(SOURCE, cls.db)
        with closing(sqlite3.connect(cls.db)) as db:
            cls.entity_id = db.execute("SELECT id FROM entities ORDER BY id LIMIT 1").fetchone()[0]
            cls.source_id = db.execute("SELECT id FROM source_references ORDER BY id LIMIT 1").fetchone()[0]
            pkg = "d" * 64
            db.execute(
                "INSERT INTO staging_packages(sha256,package_name,asset_schema,source_book_sha256,row_count,imported_at) "
                "VALUES(?,?,?,?,?,?)", (pkg, "promo-fixture", "test", None, 12, "2026-12-31T00:00:00+00:00"))
            assets = [
                ("asset-ok",        "batch-a", "candidate", "lok",  {"name":"候选OK"},          [], []),
                ("asset-needs",     "batch-a", "candidate", "ln",   {"name":"待审"},            [], []),
                ("asset-rejected",  "batch-a", "candidate", "lr",   {"name":"被拒"},            [], []),
                ("asset-duplicate", "batch-a", "candidate", "ld",   {"name":"重复"},            [], []),
                ("asset-unsupported","batch-a","candidate", "lu",   {"name":"不支持"},          [], []),
                ("asset-unreviewed","batch-a", "candidate", "lur",  {"name":"未审核"},          [], []),
                ("asset-badreason", "batch-a", "candidate", "lbr",  {"name":"原因空白"},        [], []),
                ("asset-srcmissing","batch-a", "candidate", "lsm",  {"name":"缺来源"},          [{"source_id":"src-ghost"}], []),
                ("asset-hassrc",    "batch-a", "candidate", "lhs",  {"name":"有来源"},          [{"source_id": None}], []),
                ("asset-target",    "batch-b", "character", "lt",   {"name":"目标实体","gender":"女"}, [], []),
                ("asset-b",         "batch-b", "candidate", "lb",   {"name":"B"},               [], []),
                # technical staging kinds resolve to registry kinds from the
                # candidate's explicit business semantics (payload.entity_kind /
                # entity_type); bare technical kinds without semantics stay
                # blocked instead of being force-guessed (004-R1 task A)
                ("asset-tech",      "batch-k", "ability_candidate", "ltech", {"payload":{"entity_kind":"skill","skill_name":"测试技能"}}, [], []),
                ("asset-tech-nosem","batch-k", "ability_candidate", "ltn",   {"skill_name":"无语义技能"}, [], []),
                ("asset-tech-blueprint","batch-k","ability_candidate","ltb", {"payload":{"entity_kind":"blueprint","name":"轻装动力臂图纸"}}, [], []),
                ("asset-entity",    "batch-k", "entity_candidate", "lent",  {"payload":{"entity_kind":"character","name":"实体候选"}}, [], []),
                ("asset-growth",    "batch-k", "growth_event", "lgrow", {"event_type":"skill_learn"}, [], []),
            ]
            # asset-hassrc references a real source
            for row in assets:
                if row[0] == "asset-hassrc":
                    row = list(row); row[5] = [{"source_id": cls.source_id}]; row = tuple(row)
                _insert_asset(db, pkg, *row)
            # revisions
            _insert_rev(db, "asset-ok", 1, {"name":"候选OK"}, "accepted", "已核验")
            _insert_rev(db, "asset-needs", 1, {"name":"待审"}, "needs_review", "待人工")
            _insert_rev(db, "asset-rejected", 1, {"name":"被拒"}, "rejected", "不要")
            _insert_rev(db, "asset-duplicate", 1, {"name":"重复"}, "duplicate", "重复")
            _insert_rev(db, "asset-unsupported", 1, {"name":"不支持"}, "unsupported", "不支持类型")
            _insert_rev(db, "asset-unreviewed", 1, {"name":"未审核"}, "unreviewed", None)
            # anomaly: accepted with tab-only reason passes SQLite trim CHECK (space-only)
            # but Python .strip() sees it blank -> must be blocked
            _insert_rev(db, "asset-badreason", 1, {"name":"原因空白"}, "accepted", "\t")
            _insert_rev(db, "asset-srcmissing", 1, {"name":"缺来源"}, "accepted", "声称有来源")
            _insert_rev(db, "asset-hassrc", 1, {"name":"有来源"}, "accepted", "已核验来源")
            _insert_rev(db, "asset-target", 1, {"name":"目标实体","gender":"女"}, "accepted", "已核验目标")
            _insert_rev(db, "asset-b", 1, {"name":"B"}, "accepted", "已核B")
            _insert_rev(db, "asset-tech", 1, {"payload":{"entity_kind":"skill","skill_name":"测试技能"}, "skill_name":"测试技能"}, "accepted", "已核验技术类候选")
            _insert_rev(db, "asset-tech-nosem", 1, {"skill_name":"无语义技能"}, "accepted", "缺业务语义待确认")
            _insert_rev(db, "asset-tech-blueprint", 1, {"payload":{"entity_kind":"blueprint","name":"轻装动力臂图纸"}}, "accepted", "图纸类待专项")
            _insert_rev(db, "asset-entity", 1, {"payload":{"entity_kind":"character","name":"实体候选"}}, "accepted", "已核验实体候选")
            _insert_rev(db, "asset-growth", 1, {"event_type":"skill_learn"}, "accepted", "成长事件走独立通道")
            # confirmed entity resolution for asset-target
            db.execute(
                "INSERT INTO staging_entity_resolutions(asset_id,revision,role,position,original_label,target_entity_id,status,reason) "
                "VALUES(?,?,?,?,?,?,?,?)",
                ("asset-target", 1, "primary", 0, "目标实体", cls.entity_id, "confirmed", "匹配"))
            db.commit()
        cls._patches = [
            patch.object(main, "DATA", cls.data_dir),
            patch.object(main, "DB", cls.db),
            patch.object(main, "BACKUPS", cls.data_dir / "backups"),
            patch.object(main, "DATA_MODE", "custom"),
            patch.object(main, "connect", lambda path=None: storage.connect(cls.db)),
            patch.object(main, "check", lambda connection: None),
            patch.object(main, "repair_legacy", lambda connection: None),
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

    def _preview(self, **params):
        return self.client.get("/api/v2/staging/promotion-preview", params=params)

    def _row(self, body, aid):
        return next(it for it in body["items"] if it["asset_id"] == aid)

    # Criterion 1: eligibility gate
    def test_eligibility_accepted_with_reason(self):
        r = self._preview(asset_id="asset-ok")
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertTrue(body["available"])
        self.assertTrue(body["read_only"])
        self.assertEqual(body["schema"]["version"], 9)
        it = self._row(body, "asset-ok")
        self.assertTrue(it["eligible"])
        self.assertFalse(any(b["category"] == "review_status" for b in it["blockers"]))
        # accepted+reason but no source ref -> missing/no_source_evidence blocker still present
        self.assertTrue(any(b["code"] == "no_source_evidence" for b in it["blockers"]))

    def test_non_accepted_dispositions_blocked(self):
        for aid, disp in [("asset-needs", "needs_review"), ("asset-rejected", "rejected"),
                          ("asset-duplicate", "duplicate"), ("asset-unsupported", "unsupported"),
                          ("asset-unreviewed", "unreviewed")]:
            body = self._preview(asset_id=aid).json()
            it = self._row(body, aid)
            self.assertFalse(it["eligible"], aid)
            cats = [b["category"] for b in it["blockers"]]
            self.assertIn("review_status", cats, f"{aid} should have review_status blocker")

    def test_accepted_blank_reason_anomaly_blocked(self):
        body = self._preview(asset_id="asset-badreason").json()
        it = self._row(body, "asset-badreason")
        self.assertFalse(it["eligible"])
        codes = [b["code"] for b in it["blockers"]]
        self.assertIn("accepted_reason_blank", codes)
        self.assertTrue(any(b["category"] == "missing" for b in it["blockers"]))

    # Criterion 2: CAS conflict
    def test_expected_revisions_conflict_returns_409(self):
        r = self._preview(asset_ids="asset-ok,asset-needs",
                          expected_revisions=json.dumps({"asset-ok": 999}))
        self.assertEqual(r.status_code, 409)
        body = r.json()
        self.assertEqual(body["code"], 409)
        self.assertEqual(body["details"]["conflicts"][0]["asset_id"], "asset-ok")
        self.assertEqual(body["details"]["conflicts"][0]["expected"], 999)
        self.assertEqual(body["details"]["conflicts"][0]["current"], 1)

    def test_expected_revisions_match_succeeds(self):
        r = self._preview(asset_id="asset-ok", expected_revisions=json.dumps({"asset-ok": 1}))
        self.assertEqual(r.status_code, 200)
        it = self._row(r.json(), "asset-ok")
        self.assertTrue(it["current"]["expected_revision_matches"])

    def test_invalid_expected_revisions_returns_400(self):
        r = self._preview(asset_id="asset-ok", expected_revisions="not-json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["code"], 400)

    # Criterion 3: source evidence
    def test_unresolvable_source_ref_blocked(self):
        body = self._preview(asset_id="asset-srcmissing").json()
        it = self._row(body, "asset-srcmissing")
        self.assertTrue(it["eligible"])  # disposition gate passes
        cats = [b["category"] for b in it["blockers"]]
        self.assertIn("source_evidence", cats)
        self.assertEqual(it["source_evidence"]["missing"], ["src-ghost"])

    def test_resolvable_source_ref_no_evidence_blocker(self):
        body = self._preview(asset_id="asset-hassrc").json()
        it = self._row(body, "asset-hassrc")
        self.assertTrue(it["eligible"])
        self.assertFalse(any(b["category"] == "source_evidence" for b in it["blockers"]))
        self.assertFalse(any(b["code"] == "no_source_evidence" for b in it["blockers"]))
        self.assertTrue(it["source_evidence"]["resolvable"][0]["exists"])

    # Criterion 4: schema incompatible global blocker
    def test_formal_target_not_ready_blocks_globally(self):
        fake = {"schema_version": 9,
                "formal_target": {"table_count": 62, "ready": False, "missing_tables": ["observations"]},
                "temporary_target": {"table_count": 70, "ready": True, "missing_tables": []},
                "actual_table_count": 61, "staging_tables_present": []}
        with patch.object(main, "schema9_status", return_value=fake):
            body = self._preview(asset_id="asset-ok").json()
        cats = [b["category"] for b in body["blockers_global"]]
        self.assertIn("schema_incompatible", cats)
        self.assertIn("schema_incompatible", body["summary"]["blocker_counts"])

    # Criterion 5 & 6 & 7: idempotent read-only, original payload stable, no writes
    def test_idempotent_readonly_no_side_effects(self):
        with closing(sqlite3.connect(self.db)) as db:
            before = {
                "staging_assets": db.execute("SELECT count(*) FROM staging_assets").fetchone()[0],
                "staging_revisions": db.execute("SELECT count(*) FROM staging_asset_revisions").fetchone()[0],
                "max_rev": db.execute("SELECT max(revision) FROM staging_asset_revisions WHERE asset_id='asset-ok'").fetchone()[0],
                "entities": db.execute("SELECT count(*) FROM entities").fetchone()[0],
                "payload": db.execute("SELECT original_payload_json FROM staging_assets WHERE asset_id='asset-ok'").fetchone()[0],
            }
        size_before = self.db.stat().st_size
        mtime_before = self.db.stat().st_mtime_ns
        sha_before = hashlib.sha256(self.db.read_bytes()).hexdigest()
        # run preview 5 times
        bodies = [self._preview(asset_ids="asset-ok,asset-hassrc,asset-target").json() for _ in range(5)]
        sha0 = bodies[0]["items"][0]["original_payload_summary"]["sha256"]
        for b in bodies:
            self.assertTrue(b["available"])
            self.assertEqual(b["items"][0]["original_payload_summary"]["sha256"], sha0)
        with closing(sqlite3.connect(self.db)) as db:
            after = {
                "staging_assets": db.execute("SELECT count(*) FROM staging_assets").fetchone()[0],
                "staging_revisions": db.execute("SELECT count(*) FROM staging_asset_revisions").fetchone()[0],
                "max_rev": db.execute("SELECT max(revision) FROM staging_asset_revisions WHERE asset_id='asset-ok'").fetchone()[0],
                "entities": db.execute("SELECT count(*) FROM entities").fetchone()[0],
                "payload": db.execute("SELECT original_payload_json FROM staging_assets WHERE asset_id='asset-ok'").fetchone()[0],
            }
        self.assertEqual(after, before)
        self.assertEqual(self.db.stat().st_size, size_before)
        # mtime may tick on some filesystems for read-only opens only if WAL writes; assert
        # the logical content is identical via sha256 (stronger than mtime)
        self.assertEqual(hashlib.sha256(self.db.read_bytes()).hexdigest(), sha_before)
        self.assertEqual(after["payload"], before["payload"])

    # Criterion 8: selection validation
    def test_no_selection_param_returns_400(self):
        r = self.client.get("/api/v2/staging/promotion-preview")
        self.assertEqual(r.status_code, 400)

    def test_multiple_selection_params_returns_400(self):
        r = self._preview(asset_id="asset-ok", unit="batch-a")
        self.assertEqual(r.status_code, 400)

    def test_missing_asset_id_returns_404(self):
        r = self._preview(asset_id="does-not-exist")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.json()["code"], 404)

    def test_asset_ids_partial_missing_reports_not_found(self):
        body = self._preview(asset_ids="asset-ok,ghost-one,ghost-two").json()
        self.assertEqual(body["not_found"], ["ghost-one", "ghost-two"])
        self.assertTrue(any(it["asset_id"] == "asset-ok" for it in body["items"]))

    def test_asset_ids_too_many_returns_400(self):
        ids = ",".join(f"a{i}" for i in range(201))
        r = self._preview(asset_ids=ids)
        self.assertEqual(r.status_code, 400)

    def test_unit_selection_returns_batch(self):
        body = self._preview(unit="batch-a").json()
        self.assertEqual(body["selection"]["mode"], "unit")
        self.assertGreaterEqual(body["summary"]["total"], 7)
        aids = {it["asset_id"] for it in body["items"]}
        self.assertIn("asset-ok", aids)
        self.assertNotIn("asset-target", aids)  # batch-b

    # Criterion 9: formal mode readable
    def test_formal_mode_still_readable(self):
        with patch.object(main, "runtime_environment", lambda: "formal"):
            r = self._preview(asset_id="asset-ok")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["environment"]["mode"], "formal")

    # target resolution + diff availability
    def test_confirmed_target_enables_diff(self):
        body = self._preview(asset_id="asset-target").json()
        it = self._row(body, "asset-target")
        self.assertEqual(it["target_entity"]["resolved_target_id"], self.entity_id)
        self.assertFalse(any(b["category"] == "target_entity" for b in it["blockers"]))
        self.assertTrue(it["diff"]["available"])
        self.assertTrue(any(c["field"] == "name" for c in it["diff"]["changes"]))

    # technical staging kinds resolve to registry kinds in the HTTP preview
    # from the candidate's explicit business semantics (same translation as the
    # CLI dry-run / simulator); bare technical kinds without semantics stay
    # blocked with missing_business_semantics instead of being force-guessed.
    def test_technical_kind_resolves_registry_kind(self):
        body = self._preview(unit="batch-k").json()
        tech = self._row(body, "asset-tech")
        self.assertEqual(tech["registry_kind"], "skill")
        self.assertEqual(tech["semantic"]["registry_kind"], "skill")
        self.assertEqual(tech["semantic"]["semantic_subtype"], "skill")
        self.assertEqual(tech["semantic"]["semantic_source"], "candidate")
        self.assertNotIn("missing_kind_mapping", [b["code"] for b in tech["blockers"]])
        self.assertTrue(tech["mapping"]["defined"])
        # explicit blueprint semantics: blocked, never coerced into skill
        bp = self._row(body, "asset-tech-blueprint")
        self.assertIsNone(bp["registry_kind"])
        self.assertIn("unsupported_semantic_subtype", [b["code"] for b in bp["blockers"]])
        self.assertEqual(bp["semantic"]["semantic_subtype"], "blueprint")
        # bare technical kind without semantics: not force-guessed
        nosem = self._row(body, "asset-tech-nosem")
        self.assertIsNone(nosem["registry_kind"])
        self.assertIn("missing_business_semantics", [b["code"] for b in nosem["blockers"]])
        ent = self._row(body, "asset-entity")
        self.assertEqual(ent["registry_kind"], "character")
        self.assertNotIn("missing_kind_mapping", [b["code"] for b in ent["blockers"]])
        # growth events promote through their own path, not the entity registry
        growth = self._row(body, "asset-growth")
        self.assertIsNone(growth["registry_kind"])
        self.assertIn("missing_kind_mapping", [b["code"] for b in growth["blockers"]])
        # raw staging kind stays in the output for audit transparency
        self.assertEqual(tech["kind"], "ability_candidate")
        self.assertEqual(ent["kind"], "entity_candidate")

    def test_summary_counts(self):
        body = self._preview(unit="batch-a").json()
        s = body["summary"]
        # batch-a: ok, needs, rejected, duplicate, unsupported, unreviewed, badreason, srcmissing, hassrc = 9
        self.assertEqual(s["total"], 9)
        self.assertGreaterEqual(s["eligible"], 3)  # ok, srcmissing, hassrc, badreason is NOT eligible
        self.assertGreaterEqual(s["blocked"], 7)
        self.assertEqual(s["blocker_counts"].get("review_status", 0), 5)
        # ready: eligible with zero blockers — hassrc is eligible and has source resolved,
        # but still has target_entity blocker (no confirmed target) -> ready=0
        self.assertEqual(s["ready"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
