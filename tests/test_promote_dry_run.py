"""Offline dry-run command tests (contract 离线dry-run-合同.md §7).

Builds a throwaway Schema 9 staging DB + a formal-compatible DB from the pilot
fixture, inserts representative staging assets, and drives
``tools.promote_staging_to_formal`` (in-process ``build_report`` / ``main``) to
verify the dry-run report, blocking behavior, decision codes, and read-only
safety. The production database is never opened.
"""
import hashlib
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from tools import promote_staging_to_formal as psf
from tools.migrate_schema9_temp import copy_and_migrate

SOURCE = Path(__file__).resolve().parents[1].parent / "HMS-Temp-Data" / "pilot-001-100" / "data" / "hms.db"


def _insert_asset(db, pkg, aid, unit, kind, lid, orig, srefs, rcands):
    db.execute(
        "INSERT INTO staging_assets(asset_id,package_sha256,unit,kind,local_id,chapters_json,"
        "source_refs_json,reference_candidates_json,locator_json,original_payload_json,row_sha256) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (aid, pkg, unit, kind, lid, "[]", json.dumps(srefs, ensure_ascii=False),
         json.dumps(rcands, ensure_ascii=False), "{}", json.dumps(orig, ensure_ascii=False), "c" * 64))


def _insert_rev(db, aid, rev, cand, disp, reason):
    db.execute(
        "INSERT INTO staging_asset_revisions(asset_id,revision,candidate_json,disposition,reason,edited_by,edited_at) "
        "VALUES(?,?,?,?,?,?,?)",
        (aid, rev, json.dumps(cand, ensure_ascii=False), disp, reason, "fixture", "2026-12-31T00:00:00+00:00"))


class PromoteDryRunTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._tmp.name)
        cls.staging_db = cls.root / "staging.db"
        cls.formal_db = cls.root / "formal.db"
        copy_and_migrate(SOURCE, cls.staging_db, include_staging=True)
        copy_and_migrate(SOURCE, cls.formal_db, include_staging=False)
        with closing(sqlite3.connect(cls.staging_db)) as db:
            cls.entity_id = db.execute("SELECT id FROM entities ORDER BY id LIMIT 1").fetchone()[0]
            cls.source_id = db.execute("SELECT id FROM source_references ORDER BY id LIMIT 1").fetchone()[0]
            pkg = "e" * 64
            db.execute("INSERT INTO staging_packages(sha256,package_name,asset_schema,source_book_sha256,row_count,imported_at) VALUES(?,?,?,?,?,?)",
                       (pkg, "dryrun-fixture", "test", None, 6, "2026-12-31T00:00:00+00:00"))
            # character: mapped fields, resolvable source, confirmed target -> ready
            _insert_asset(db, pkg, "char-ready", "batch-c", "character", "lcr", {"name": "甲"}, [{"source_id": cls.source_id}], [])
            _insert_rev(db, "char-ready", 1, {"name": "甲", "gender": "女"}, "accepted", "ok")
            db.execute("INSERT INTO staging_entity_resolutions(asset_id,revision,role,position,original_label,target_entity_id,status,reason) VALUES(?,?,?,?,?,?,?,?)",
                       ("char-ready", 1, "primary", 0, "甲", cls.entity_id, "confirmed", "match"))
            # character with an unmapped field -> blocked unmapped_field
            _insert_asset(db, pkg, "char-unmapped", "batch-c", "character", "lu", {"name": "乙"}, [{"source_id": cls.source_id}], [])
            _insert_rev(db, "char-unmapped", 1, {"name": "乙", "weird_field": 1}, "accepted", "ok")
            db.execute("INSERT INTO staging_entity_resolutions(asset_id,revision,role,position,original_label,target_entity_id,status,reason) VALUES(?,?,?,?,?,?,?,?)",
                       ("char-unmapped", 1, "primary", 0, "乙", cls.entity_id, "confirmed", "match"))
            # candidate kind -> missing_kind_mapping
            _insert_asset(db, pkg, "cand-kind", "batch-c", "candidate", "lck", {"name": "丙"}, [{"source_id": cls.source_id}], [])
            _insert_rev(db, "cand-kind", 1, {"name": "丙"}, "accepted", "ok")
            # character without source -> needs_more_evidence
            _insert_asset(db, pkg, "char-noev", "batch-c", "character", "lne", {"name": "丁"}, [], [])
            _insert_rev(db, "char-noev", 1, {"name": "丁", "gender": "男"}, "accepted", "ok")
            # character referencing a nonexistent source -> needs_more_evidence
            _insert_asset(db, pkg, "char-badsrc", "batch-c", "character", "lbs", {"name": "戊"}, [{"source_id": "ghost"}], [])
            _insert_rev(db, "char-badsrc", 1, {"name": "戊"}, "accepted", "ok")
            # confirmed targets for the pure-evidence cases so only the source issue blocks
            for aid, label in (("char-noev", "丁"), ("char-badsrc", "戊")):
                db.execute("INSERT INTO staging_entity_resolutions(asset_id,revision,role,position,original_label,target_entity_id,status,reason) VALUES(?,?,?,?,?,?,?,?)",
                           (aid, 1, "primary", 0, label, cls.entity_id, "confirmed", "match"))
            db.commit()

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _find(self, report, aid):
        return next(c for c in report["candidates"] if c["asset_id"] == aid)

    def test_ready_candidate_has_no_blockers(self):
        report, code = psf.build_report(staging_db=self.staging_db, formal_db=self.formal_db,
                                        selection_spec="asset_ids=char-ready", manifest_path=None,
                                        operator="dsh", reason="r", expected_revisions=None,
                                        require_schema9=True)
        self.assertEqual(code, psf.EXIT_OK)
        c = self._find(report, "char-ready")
        self.assertEqual(c["review_decision"], "ready")
        self.assertEqual(c["blockers"], [])
        self.assertTrue(c["mapping"]["defined"])
        self.assertEqual(c["mapping"]["entity_type"], "character")
        self.assertEqual(c["target_entity"]["match"], "exact_single")
        self.assertTrue(c["diff"]["available"])
        self.assertIn("character_profiles", c["formal_write_projection"]["tables"])

    def test_missing_kind_mapping_blocks(self):
        report, code = psf.build_report(staging_db=self.staging_db, formal_db=self.formal_db,
                                        selection_spec="asset_id=cand-kind", manifest_path=None,
                                        operator=None, reason=None, expected_revisions=None, require_schema9=True)
        self.assertEqual(code, psf.EXIT_OK)
        c = self._find(report, "cand-kind")
        self.assertEqual(c["review_decision"], "blocked")
        self.assertIn("missing_kind_mapping", [b["code"] for b in c["blockers"]])
        self.assertNotIn("needs_more_evidence", c["decision_codes"])
        self.assertEqual(c["formal_write_projection"]["tables"], [])

    def test_unmapped_field_blocks(self):
        report, _ = psf.build_report(staging_db=self.staging_db, formal_db=self.formal_db,
                                     selection_spec="asset_id=char-unmapped", manifest_path=None,
                                     operator=None, reason=None, expected_revisions=None, require_schema9=True)
        c = self._find(report, "char-unmapped")
        codes = [b["code"] for b in c["blockers"]]
        self.assertIn("unmapped_field", codes)
        self.assertEqual(c["review_decision"], "blocked")
        self.assertEqual(c["mapping"]["unmapped_fields"], ["weird_field"])

    def test_needs_more_evidence_not_interchanged_with_blocked(self):
        report, _ = psf.build_report(staging_db=self.staging_db, formal_db=self.formal_db,
                                     selection_spec="asset_ids=char-noev,char-badsrc", manifest_path=None,
                                     operator=None, reason=None, expected_revisions=None, require_schema9=True)
        for aid in ("char-noev", "char-badsrc"):
            c = self._find(report, aid)
            self.assertEqual(c["review_decision"], "needs_more_evidence", aid)
            self.assertIn("needs_more_evidence", c["decision_codes"], aid)
            self.assertNotIn("blocked", c["decision_codes"], aid)

    def test_revision_conflict_decision(self):
        report, _ = psf.build_report(staging_db=self.staging_db, formal_db=self.formal_db,
                                     selection_spec="asset_id=char-ready", manifest_path=None,
                                     operator=None, reason=None, expected_revisions={"char-ready": 999},
                                     require_schema9=True)
        c = self._find(report, "char-ready")
        self.assertEqual(c["review_decision"], "revision_conflict")
        self.assertIn("revision_conflict", c["decision_codes"])

    def test_duplicate_idempotency_key_is_already_applied(self):
        manifest = self.root / "dup.json"
        manifest.write_text(json.dumps({"items": [
            {"selection": {"mode": "asset_id", "value": "char-ready"}},
            {"selection": {"mode": "asset_id", "value": "char-ready"}},
        ]}), encoding="utf-8")
        report, code = psf.build_report(staging_db=self.staging_db, formal_db=self.formal_db,
                                        selection_spec=None, manifest_path=str(manifest),
                                        operator=None, reason=None, expected_revisions=None, require_schema9=True)
        self.assertEqual(code, psf.EXIT_OK)
        decisions = [c["review_decision"] for c in report["candidates"]]
        self.assertEqual(decisions, ["ready", "already_applied"])
        self.assertEqual(report["candidates"][0]["idempotency_key"], report["candidates"][1]["idempotency_key"])
        self.assertEqual(report["candidates"][0]["content_hash"], report["candidates"][1]["content_hash"])

    def test_non_dry_run_is_rejected_without_opening_db(self):
        size_before = self.staging_db.stat().st_size
        sha_before = hashlib.sha256(self.staging_db.read_bytes()).hexdigest()
        code = psf.main(["--staging-db", str(self.staging_db), "--selection", "asset_id=char-ready"])
        self.assertEqual(code, psf.EXIT_WRITE_REJECTED)
        self.assertEqual(self.staging_db.stat().st_size, size_before)
        self.assertEqual(hashlib.sha256(self.staging_db.read_bytes()).hexdigest(), sha_before)

    def test_readonly_no_db_mutation(self):
        s_size = self.staging_db.stat().st_size
        s_sha = hashlib.sha256(self.staging_db.read_bytes()).hexdigest()
        f_size = self.formal_db.stat().st_size
        f_sha = hashlib.sha256(self.formal_db.read_bytes()).hexdigest()
        with closing(sqlite3.connect(self.staging_db)) as db:
            revs_before = db.execute("SELECT count(*) FROM staging_asset_revisions").fetchone()[0]
            payload_before = db.execute("SELECT original_payload_json FROM staging_assets WHERE asset_id='char-ready'").fetchone()[0]
        report, code = psf.build_report(staging_db=self.staging_db, formal_db=self.formal_db,
                                        selection_spec="unit=batch-c", manifest_path=None,
                                        operator="dsh", reason="r", expected_revisions=None, require_schema9=True)
        self.assertEqual(code, psf.EXIT_OK)
        self.assertEqual(self.staging_db.stat().st_size, s_size)
        self.assertEqual(hashlib.sha256(self.staging_db.read_bytes()).hexdigest(), s_sha)
        self.assertEqual(self.formal_db.stat().st_size, f_size)
        self.assertEqual(hashlib.sha256(self.formal_db.read_bytes()).hexdigest(), f_sha)
        with closing(sqlite3.connect(self.staging_db)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM staging_asset_revisions").fetchone()[0], revs_before)
            self.assertEqual(db.execute("SELECT original_payload_json FROM staging_assets WHERE asset_id='char-ready'").fetchone()[0], payload_before)
        with closing(sqlite3.connect(self.staging_db)) as db:
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertNotIn("promotion_audits", tables)
        self.assertFalse(report["safety"]["write_path_available"])

    def test_formal_schema_incompatible_blocks(self):
        # build a non-schema9 formal db (pilot source is schema 8)
        bad_formal = self.root / "badformal.db"
        import shutil
        shutil.copyfile(SOURCE, bad_formal)
        report, _ = psf.build_report(staging_db=self.staging_db, formal_db=bad_formal,
                                     selection_spec="asset_id=char-ready", manifest_path=None,
                                     operator=None, reason=None, expected_revisions=None, require_schema9=True)
        c = self._find(report, "char-ready")
        self.assertIn("blocked", c["decision_codes"])
        self.assertTrue(any(b["category"] == "schema_incompatible" for b in c["blockers"]))

    def test_formal_db_in_protected_dir_rejected(self):
        from backend.app.core.config import shared_data_dir, PROJECT_ROOT
        protected = shared_data_dir(PROJECT_ROOT) / "hms.db"
        report, code = psf.build_report(staging_db=self.staging_db, formal_db=protected,
                                        selection_spec="asset_id=char-ready", manifest_path=None,
                                        operator=None, reason=None, expected_revisions=None, require_schema9=True)
        self.assertEqual(code, psf.EXIT_FORMAL_SAFETY)
        self.assertIsNone(report)

    def test_manifest_invalid_returns_manifest_error(self):
        bad = self.root / "bad.json"
        bad.write_text("not json", encoding="utf-8")
        report, code = psf.build_report(staging_db=self.staging_db, formal_db=self.formal_db,
                                        selection_spec=None, manifest_path=str(bad),
                                        operator=None, reason=None, expected_revisions=None, require_schema9=True)
        self.assertEqual(code, psf.EXIT_MANIFEST_INVALID)

    def test_audit_preview_not_persisted(self):
        report, _ = psf.build_report(staging_db=self.staging_db, formal_db=self.formal_db,
                                     selection_spec="asset_id=char-ready", manifest_path=None,
                                     operator="dsh", reason="r", expected_revisions=None, require_schema9=True)
        c = self._find(report, "char-ready")
        ap = c["audit_preview"]
        self.assertEqual(ap["dry_run"], 1)
        self.assertEqual(ap["result"], "preview_only")
        self.assertEqual(ap["decision"], "ready")
        self.assertEqual(ap["asset_id"], "char-ready")
        # confirm no table was created in either db
        for path in (self.staging_db, self.formal_db):
            with closing(sqlite3.connect(path)) as db:
                tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertNotIn("promotion_audits", tables)


if __name__ == "__main__":
    unittest.main(verbosity=2)
