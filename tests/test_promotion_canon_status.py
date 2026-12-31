"""U-13 canon_status state-machine tests.

Covers docs/review/HMS-PARALLEL-012/canon-status-状态机合同.md:
legal transitions pass, illegal transitions are blocked (not auto-advanced),
unknown values rejected, and the sandbox projection changes canon_status only
on a legal requested transition (never auto-advances to another state).
"""
import json
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from backend.app.services import storage
from backend.app.services import promotion_canon_status as pcs
from tools import promote_staging_to_formal as psf
from tools.migrate_schema9_temp import copy_and_migrate

SOURCE = Path(__file__).resolve().parents[1].parent / "HMS-Temp-Data" / "pilot-001-100" / "data" / "hms.db"
AUTH = dict(principal_id="u123", role="promotion_approver", auth_source="feishu",
            authenticated_at="2026-12-31T00:00:00+00:00", approval_reference="APP-1")


def _insert_asset(db, pkg, aid, lid, orig, srefs):
    db.execute(
        "INSERT INTO staging_assets(asset_id,package_sha256,unit,kind,local_id,chapters_json,"
        "source_refs_json,reference_candidates_json,locator_json,original_payload_json,row_sha256) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (aid, pkg, "batch-s", "character", lid, "[]", json.dumps(srefs, ensure_ascii=False),
         "[]", "{}", json.dumps(orig, ensure_ascii=False), "c" * 64))


def _insert_rev(db, aid, rev, cand, disp, reason):
    db.execute(
        "INSERT INTO staging_asset_revisions(asset_id,revision,candidate_json,disposition,reason,edited_by,edited_at) "
        "VALUES(?,?,?,?,?,?,?)",
        (aid, rev, json.dumps(cand, ensure_ascii=False), disp, reason, "fixture", "2026-12-31T00:00:00+00:00"))


class CanonStatusTransitionTests(unittest.TestCase):
    def test_identity_and_known_legal(self):
        self.assertTrue(pcs.is_legal_canon_status_transition("proposed", "proposed"))
        self.assertTrue(pcs.is_legal_canon_status_transition("proposed", "verified"))
        self.assertIsNone(pcs.canon_status_transition_error("proposed", "verified"))

    def test_illegal_transitions_blocked(self):
        # draft graph: verified -> proposed is not allowed
        self.assertFalse(pcs.is_legal_canon_status_transition("verified", "proposed"))
        self.assertIsNotNone(pcs.canon_status_transition_error("verified", "proposed"))
        # deprecated -> verified not allowed
        self.assertFalse(pcs.is_legal_canon_status_transition("deprecated", "verified"))

    def test_no_proposed_change_is_always_legal(self):
        self.assertTrue(pcs.is_legal_canon_status_transition("verified", None))
        self.assertIsNone(pcs.canon_status_transition_error("verified", None))

    def test_unknown_value_rejected(self):
        self.assertFalse(pcs.is_legal_canon_status_transition("proposed", "not_a_status"))
        self.assertIsNotNone(pcs.canon_status_transition_error("proposed", "not_a_status"))


class CanonStatusSimulationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._tmp.name)
        cls.staging_db = cls.root / "staging.db"
        cls.base_sandbox = cls.root / "base_sandbox.db"
        copy_and_migrate(SOURCE, cls.staging_db, include_staging=True)
        copy_and_migrate(SOURCE, cls.base_sandbox, include_staging=False)
        with closing(sqlite3.connect(cls.staging_db)) as db:
            cls.entity_id = db.execute("SELECT id FROM entities ORDER BY id LIMIT 1").fetchone()[0]
            cls.source_id = db.execute("SELECT id FROM source_references ORDER BY id LIMIT 1").fetchone()[0]
            pkg = "a" * 64
            db.execute("INSERT INTO staging_packages(sha256,package_name,asset_schema,source_book_sha256,row_count,imported_at) VALUES(?,?,?,?,?,?)",
                       (pkg, "cs-fixture", "test", None, 2, "2026-12-31T00:00:00+00:00"))
        with closing(storage.connect(cls.base_sandbox, readonly=True)) as c:
            cls.current_status = c.execute(
                "SELECT canon_status FROM entities WHERE id=?", (cls.entity_id,)).fetchone()[0]

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _fresh_sandbox(self, name):
        target = self.root / name
        shutil.copyfile(self.base_sandbox, target)
        return target

    def _staging_copy(self, name):
        target = self.root / name
        shutil.copyfile(self.staging_db, target)
        return target

    def _canon_status(self, path):
        with closing(storage.connect(path, readonly=True)) as c:
            return c.execute("SELECT canon_status FROM entities WHERE id=?",
                             (self.entity_id,)).fetchone()[0]

    def test_illegal_transition_blocked_no_auto_advance(self):
        allowed = pcs.CANON_STATUS_TRANSITIONS.get(self.current_status, set())
        statuses = list(pcs.canon_status_values())
        illegal = next((s for s in statuses if s not in allowed and s != self.current_status), None)
        self.assertIsNotNone(illegal, f"no illegal target for current={self.current_status}")
        staging = self._staging_copy("cs_block_staging.db")
        with closing(sqlite3.connect(staging)) as db:
            _insert_asset(db, "a" * 64, "char-cs-bad", "cb", {"name": "己"}, [{"source_id": self.source_id}])
            _insert_rev(db, "char-cs-bad", 1, {"name": "己", "canon_status": illegal}, "accepted", "ok")
            db.execute("INSERT INTO staging_entity_resolutions(asset_id,revision,role,position,original_label,target_entity_id,status,reason) VALUES(?,?,?,?,?,?,?,?)",
                       ("char-cs-bad", 1, "primary", 0, "己", self.entity_id, "confirmed", "match"))
            db.commit()
        sandbox = self._fresh_sandbox("cs_block_sandbox.db")
        before = self._canon_status(sandbox)
        r, code = psf.run_simulation(staging_db=staging, sandbox_db=sandbox,
                                     selection_spec="asset_id=char-cs-bad", manifest_path=None,
                                     expected_revisions=None, environment="sandbox",
                                     operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(code, psf.EXIT_OK)
        cand = r["candidates"][0]
        self.assertEqual(cand["decision"], "blocked")
        self.assertTrue(any(b["code"] == "canon_status_transition_invalid" for b in cand["blockers"]))
        # 不自动推进、不写入：canon_status 保持不变
        self.assertEqual(self._canon_status(sandbox), before)

    def test_legal_transition_applies_and_does_not_auto_advance(self):
        allowed = pcs.CANON_STATUS_TRANSITIONS.get(self.current_status, set())
        legal = next((s for s in allowed if s != self.current_status), self.current_status)
        staging = self._staging_copy("cs_ok_staging.db")
        with closing(sqlite3.connect(staging)) as db:
            _insert_asset(db, "a" * 64, "char-cs-ok", "co", {"name": "庚"}, [{"source_id": self.source_id}])
            _insert_rev(db, "char-cs-ok", 1, {"name": "庚", "canon_status": legal}, "accepted", "ok")
            db.execute("INSERT INTO staging_entity_resolutions(asset_id,revision,role,position,original_label,target_entity_id,status,reason) VALUES(?,?,?,?,?,?,?,?)",
                       ("char-cs-ok", 1, "primary", 0, "庚", self.entity_id, "confirmed", "match"))
            db.commit()
        sandbox = self._fresh_sandbox("cs_ok_sandbox.db")
        r, code = psf.run_simulation(staging_db=staging, sandbox_db=sandbox,
                                     selection_spec="asset_id=char-cs-ok", manifest_path=None,
                                     expected_revisions=None, environment="sandbox",
                                     operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(code, psf.EXIT_OK)
        cand = r["candidates"][0]
        self.assertEqual(cand["decision"], "ready")
        self.assertEqual(cand["result"], "applied")
        # 写入的是候选请求的合法值（不是自动推进到其它值）
        self.assertEqual(self._canon_status(sandbox), legal)


if __name__ == "__main__":
    unittest.main(verbosity=2)
