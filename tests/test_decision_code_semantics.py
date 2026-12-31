"""Decision-code semantics acceptance tests (HMS-PARALLEL-014 阶段十四).

Locks the ChatGPT-阶段十四 口径 for ``needs_more_evidence`` vs ``blocked``:

* ``no_source_evidence`` / ``source_ref_unresolvable`` /
  ``source_evidence_unrelatable`` -> decision code ``needs_more_evidence``;
  result ``not_applied``; status unchanged; no promotion write (sandbox nor
  formal); original payload unchanged.
* blocked-family examples (unknown kind, unmapped field, invalid structure,
  zero/multiple confirmed targets, revision conflict, schema incompatible) map
  to ``blocked`` / ``revision_conflict`` and never write.
* auth gate failure (missing/invalid auth fields) -> exit code 8, no write.
* ``needs_more_evidence`` is re-applied after supplementing resolvable source
  evidence; ``blocked`` stays blocked until the root cause is fixed.
* aggregation precedence: ``blocked`` > ``revision_conflict`` >
  ``needs_more_evidence`` > ``already_applied`` > ``ready``.
* the production / formal DB is only ever opened read-only and stays
  byte-identical across the whole class.

Mirrors the fixtures in ``test_promotion_simulator.py`` /
``test_promotion_canon_status.py``. No production write path is exercised.
"""
import hashlib
import json
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from backend.app.core.config import PROJECT_ROOT, shared_data_dir
from backend.app.services import storage
from backend.app.services import promotion_decisions as pd
from tools import promote_staging_to_formal as psf
from tools.migrate_schema9_temp import copy_and_migrate

SOURCE = Path(__file__).resolve().parents[1].parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"
PROD_DB = shared_data_dir(PROJECT_ROOT) / "hms.db"

AUTH = dict(principal_id="u123", role="promotion_approver", auth_source="feishu",
            authenticated_at="2026-12-31T00:00:00+00:00", approval_reference="APP-1")

# Contract-locked blocker -> decision mapping (阶段十四口径).
EXPECTED_MAPPING = {
    ("missing", "no_source_evidence"): "needs_more_evidence",
    ("source_evidence", "source_ref_unresolvable"): "needs_more_evidence",
    ("source_evidence", "source_evidence_unrelatable"): "needs_more_evidence",
    ("review_status", "disposition_not_accepted"): "blocked",
    ("missing", "accepted_reason_blank"): "blocked",
    ("target_entity", "no_confirmed_target"): "blocked",
    ("target_entity", "multiple_confirmed_targets"): "blocked",
    ("mapping", "missing_kind_mapping"): "blocked",
    ("mapping", "unmapped_field"): "blocked",
    ("mapping", "structure_invalid"): "blocked",
    ("mapping", "normalization_failed"): "blocked",
    ("mapping", "registry_invalid"): "blocked",
    ("canon_status", "canon_status_transition_invalid"): "blocked",
    ("schema_incompatible", "formal_target_not_ready"): "blocked",
    ("schema_incompatible", "staging_unavailable"): "blocked",
    ("schema_incompatible", "formal_table_missing"): "blocked",
    ("conflict", "revision_conflict"): "revision_conflict",
}


def _snapshot(path: Path) -> dict:
    return {"size": path.stat().st_size, "mtime": path.stat().st_mtime,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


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


def _insert_resolution(db, aid, rev, position, target_id):
    db.execute(
        "INSERT INTO staging_entity_resolutions(asset_id,revision,role,position,original_label,target_entity_id,status,reason) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (aid, rev, "primary", position, "label", target_id, "confirmed", "match"))


def _update_asset_srefs(staging, aid, srefs):
    with closing(sqlite3.connect(staging)) as db:
        db.execute("UPDATE staging_assets SET source_refs_json=? WHERE asset_id=?",
                   (json.dumps(srefs, ensure_ascii=False), aid))
        db.commit()


def _update_asset_kind(staging, aid, kind):
    with closing(sqlite3.connect(staging)) as db:
        db.execute("UPDATE staging_assets SET kind=? WHERE asset_id=?", (kind, aid))
        db.commit()


class DecisionMappingContractTests(unittest.TestCase):
    """Pure unit-level locking of the blocker -> decision mapping + precedence."""

    def test_blocker_mapping_locks_phase14_contract(self):
        for key, expected in EXPECTED_MAPPING.items():
            self.assertEqual(pd.decision_for_blocker({"category": key[0], "code": key[1]}),
                             expected, f"{key} should map to {expected}")

    def test_evidence_codes_never_map_to_blocked(self):
        evidence = [("missing", "no_source_evidence"),
                    ("source_evidence", "source_ref_unresolvable"),
                    ("source_evidence", "source_evidence_unrelatable")]
        codes = pd.decision_codes_for_blockers(
            [{"category": c, "code": x} for c, x in evidence])
        self.assertEqual(codes, ["needs_more_evidence"])

    def test_blocked_examples_never_map_to_needs_more_evidence(self):
        blocked = [("mapping", "missing_kind_mapping"),
                   ("mapping", "unmapped_field"),
                   ("mapping", "structure_invalid"),
                   ("target_entity", "no_confirmed_target"),
                   ("target_entity", "multiple_confirmed_targets"),
                   ("schema_incompatible", "formal_target_not_ready"),
                   ("conflict", "revision_conflict")]
        codes = pd.decision_codes_for_blockers(
            [{"category": c, "code": x} for c, x in blocked])
        self.assertIn("blocked", codes)
        self.assertNotIn("needs_more_evidence", codes)

    def test_precedence_locked(self):
        self.assertEqual(pd.review_decision(["blocked", "needs_more_evidence"]), "blocked")
        self.assertEqual(pd.review_decision(["revision_conflict", "needs_more_evidence"]),
                         "revision_conflict")
        self.assertEqual(pd.review_decision(["needs_more_evidence"]), "needs_more_evidence")
        self.assertEqual(pd.review_decision(["blocked", "revision_conflict"]), "blocked")
        self.assertEqual(pd.review_decision([]), "ready")
        self.assertEqual(pd.review_decision([], already_applied=True), "already_applied")
        self.assertEqual(pd.review_decision(["needs_more_evidence"], already_applied=True),
                         "needs_more_evidence")


class DecisionSemanticsSimulationTests(unittest.TestCase):
    """End-to-end simulation locking result / no-write / retry invariants."""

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
            db.execute(
                "INSERT INTO staging_packages(sha256,package_name,asset_schema,source_book_sha256,row_count,imported_at) "
                "VALUES(?,?,?,?,?,?)",
                (pkg, "sem-fixture", "test", None, 1, "2026-12-31T00:00:00+00:00"))
        cls.prod_snap = _snapshot(PROD_DB) if PROD_DB.is_file() else None
        cls.staging_snap = _snapshot(cls.staging_db)

    @classmethod
    def tearDownClass(cls):
        if cls.prod_snap is not None:
            assert _snapshot(PROD_DB) == cls.prod_snap, "正式库被修改！"
        cls._tmp.cleanup()

    def _fresh_sandbox(self, name):
        target = self.root / name
        shutil.copyfile(self.base_sandbox, target)
        return target

    def _staging_copy(self, name):
        target = self.root / name
        shutil.copyfile(self.staging_db, target)
        return target

    def _snapshot_sandbox(self, path):
        with closing(storage.connect(path, readonly=True)) as c:
            ent = c.execute("SELECT id,name,canon_status FROM entities WHERE id=?",
                            (self.entity_id,)).fetchone()
            audit = c.execute("SELECT count(*) FROM promotion_audits").fetchone()[0] \
                if psf._table_exists(c, "promotion_audits") else 0
        return {"name": ent["name"], "canon_status": ent["canon_status"], "audit_rows": audit}

    def _make_asset(self, staging, aid, *, kind="character", srefs, cand,
                    with_resolution=True, resolution_count=1, rev=1):
        with closing(sqlite3.connect(staging)) as db:
            _insert_asset(db, "a" * 64, aid, "batch-s", kind, aid[-4:], {"name": cand.get("name")},
                          srefs, [])
            _insert_rev(db, aid, rev, cand, "accepted", "ok")
            if with_resolution:
                for i in range(resolution_count):
                    tid = self.entity_id if i == 0 else (
                        db.execute("SELECT id FROM entities WHERE id!=? ORDER BY id LIMIT 1",
                                   (self.entity_id,)).fetchone()[0])
                    _insert_resolution(db, aid, rev, i, tid)
            db.commit()

    # ---- needs_more_evidence: no write / status unchanged ----

    def test_no_source_evidence_needs_more_evidence_no_write(self):
        staging = self._staging_copy("s_noev.db")
        self._make_asset(staging, "char-noev", srefs=[], cand={"name": "癸"})
        sandbox = self._fresh_sandbox("sb_noev.db")
        before = self._snapshot_sandbox(sandbox)
        r, code = psf.run_simulation(
            staging_db=staging, sandbox_db=sandbox, selection_spec="asset_id=char-noev",
            manifest_path=None, expected_revisions=None, environment="sandbox",
            operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(code, psf.EXIT_OK)
        cand = r["candidates"][0]
        self.assertEqual(cand["decision"], "needs_more_evidence")
        self.assertEqual(cand["result"], "not_applied")
        self.assertTrue(any(b["code"] == "no_source_evidence" for b in cand["blockers"]))
        self.assertEqual(cand["audit_preview"]["decision_codes_json"], ["needs_more_evidence"])
        after = self._snapshot_sandbox(sandbox)
        self.assertEqual(after, before, "no write on needs_more_evidence")

    def test_source_ref_unresolvable_needs_more_evidence_no_write(self):
        staging = self._staging_copy("s_unres.db")
        self._make_asset(staging, "char-unres",
                         srefs=[{"source_id": "does-not-exist-xyz"}], cand={"name": "子"})
        sandbox = self._fresh_sandbox("sb_unres.db")
        before = self._snapshot_sandbox(sandbox)
        r, code = psf.run_simulation(
            staging_db=staging, sandbox_db=sandbox, selection_spec="asset_id=char-unres",
            manifest_path=None, expected_revisions=None, environment="sandbox",
            operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(code, psf.EXIT_OK)
        cand = r["candidates"][0]
        self.assertEqual(cand["decision"], "needs_more_evidence")
        self.assertEqual(cand["result"], "not_applied")
        self.assertTrue(any(b["code"] == "source_ref_unresolvable" for b in cand["blockers"]))
        self.assertEqual(self._snapshot_sandbox(sandbox), before)

    # ---- blocked: no write ----

    def test_blocked_missing_kind_mapping_no_write(self):
        staging = self._staging_copy("s_kind.db")
        self._make_asset(staging, "w-bad", kind="widget",
                         srefs=[{"source_id": self.source_id}], cand={"name": "丑"})
        sandbox = self._fresh_sandbox("sb_kind.db")
        before = self._snapshot_sandbox(sandbox)
        r, code = psf.run_simulation(
            staging_db=staging, sandbox_db=sandbox, selection_spec="asset_id=w-bad",
            manifest_path=None, expected_revisions=None, environment="sandbox",
            operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(code, psf.EXIT_OK)
        cand = r["candidates"][0]
        self.assertEqual(cand["decision"], "blocked")
        self.assertEqual(cand["result"], "not_applied")
        self.assertTrue(any(b["code"] == "missing_kind_mapping" for b in cand["blockers"]))
        self.assertEqual(self._snapshot_sandbox(sandbox), before)

    def test_blocked_unmapped_field_no_write(self):
        staging = self._staging_copy("s_unmapped.db")
        self._make_asset(staging, "char-unmapped",
                         srefs=[{"source_id": self.source_id}],
                         cand={"name": "寅", "weird_field": 1})
        sandbox = self._fresh_sandbox("sb_unmapped.db")
        before = self._snapshot_sandbox(sandbox)
        r, code = psf.run_simulation(
            staging_db=staging, sandbox_db=sandbox, selection_spec="asset_id=char-unmapped",
            manifest_path=None, expected_revisions=None, environment="sandbox",
            operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(code, psf.EXIT_OK)
        cand = r["candidates"][0]
        self.assertEqual(cand["decision"], "blocked")
        self.assertTrue(any(b["code"] == "unmapped_field" for b in cand["blockers"]))
        self.assertEqual(self._snapshot_sandbox(sandbox), before)

    def test_blocked_structure_invalid_no_write(self):
        staging = self._staging_copy("s_struct.db")
        self._make_asset(staging, "char-struct",
                         srefs=[{"source_id": self.source_id}],
                         cand={"name": "卯", "aliases": "not-a-list"})
        sandbox = self._fresh_sandbox("sb_struct.db")
        before = self._snapshot_sandbox(sandbox)
        r, code = psf.run_simulation(
            staging_db=staging, sandbox_db=sandbox, selection_spec="asset_id=char-struct",
            manifest_path=None, expected_revisions=None, environment="sandbox",
            operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(code, psf.EXIT_OK)
        cand = r["candidates"][0]
        self.assertEqual(cand["decision"], "blocked")
        self.assertTrue(any(b["code"] == "structure_invalid" for b in cand["blockers"]),
                        cand["blockers"])
        self.assertEqual(self._snapshot_sandbox(sandbox), before)

    def test_blocked_no_confirmed_target_no_write(self):
        staging = self._staging_copy("s_notarget.db")
        self._make_asset(staging, "char-notarget",
                         srefs=[{"source_id": self.source_id}], cand={"name": "辰"},
                         with_resolution=False)
        sandbox = self._fresh_sandbox("sb_notarget.db")
        before = self._snapshot_sandbox(sandbox)
        r, code = psf.run_simulation(
            staging_db=staging, sandbox_db=sandbox, selection_spec="asset_id=char-notarget",
            manifest_path=None, expected_revisions=None, environment="sandbox",
            operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(code, psf.EXIT_OK)
        cand = r["candidates"][0]
        self.assertEqual(cand["decision"], "blocked")
        self.assertTrue(any(b["code"] == "no_confirmed_target" for b in cand["blockers"]))
        self.assertEqual(self._snapshot_sandbox(sandbox), before)

    def test_blocked_multiple_confirmed_targets_no_write(self):
        staging = self._staging_copy("s_multitarget.db")
        self._make_asset(staging, "char-multi",
                         srefs=[{"source_id": self.source_id}], cand={"name": "巳"},
                         resolution_count=2)
        sandbox = self._fresh_sandbox("sb_multi.db")
        before = self._snapshot_sandbox(sandbox)
        r, code = psf.run_simulation(
            staging_db=staging, sandbox_db=sandbox, selection_spec="asset_id=char-multi",
            manifest_path=None, expected_revisions=None, environment="sandbox",
            operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(code, psf.EXIT_OK)
        cand = r["candidates"][0]
        self.assertEqual(cand["decision"], "blocked")
        self.assertTrue(any(b["code"] == "multiple_confirmed_targets" for b in cand["blockers"]))
        self.assertEqual(self._snapshot_sandbox(sandbox), before)

    def test_revision_conflict_not_written(self):
        staging = self._staging_copy("s_conflict.db")
        self._make_asset(staging, "char-conflict",
                         srefs=[{"source_id": self.source_id}], cand={"name": "午"})
        sandbox = self._fresh_sandbox("sb_conflict.db")
        before = self._snapshot_sandbox(sandbox)
        r, code = psf.run_simulation(
            staging_db=staging, sandbox_db=sandbox, selection_spec="asset_id=char-conflict",
            manifest_path=None, expected_revisions={"char-conflict": 999},  # wrong revision -> conflict
            environment="sandbox", operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(code, psf.EXIT_OK)
        cand = r["candidates"][0]
        self.assertIn(cand["decision"], ("revision_conflict", "blocked"))
        self.assertEqual(cand["result"], "not_applied")
        self.assertTrue(any(b["code"] == "revision_conflict" for b in cand["blockers"]))
        self.assertEqual(self._snapshot_sandbox(sandbox), before)

    # ---- aggregation precedence ----

    def test_aggregation_blocked_over_needs_more_evidence(self):
        staging = self._staging_copy("s_agg.db")
        # unknown kind (blocked) + no source evidence (needs_more_evidence)
        self._make_asset(staging, "w-agg", kind="widget", srefs=[], cand={"name": "未"})
        sandbox = self._fresh_sandbox("sb_agg.db")
        r, code = psf.run_simulation(
            staging_db=staging, sandbox_db=sandbox, selection_spec="asset_id=w-agg",
            manifest_path=None, expected_revisions=None, environment="sandbox",
            operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(code, psf.EXIT_OK)
        cand = r["candidates"][0]
        self.assertEqual(cand["decision"], "blocked")
        codes = cand["audit_preview"]["decision_codes_json"]
        self.assertIn("blocked", codes)
        self.assertIn("needs_more_evidence", codes)
        self.assertEqual(codes[0], "blocked")

    # ---- retry: supplement evidence / fix root cause ----

    def test_supplement_evidence_then_applied(self):
        staging = self._staging_copy("s_retry_ev.db")
        self._make_asset(staging, "char-retry-ev", srefs=[], cand={"name": "申"})
        sandbox = self._fresh_sandbox("sb_retry_ev1.db")
        before = self._snapshot_sandbox(sandbox)
        r1, _ = psf.run_simulation(
            staging_db=staging, sandbox_db=sandbox, selection_spec="asset_id=char-retry-ev",
            manifest_path=None, expected_revisions=None, environment="sandbox",
            operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(r1["candidates"][0]["decision"], "needs_more_evidence")
        self.assertEqual(self._snapshot_sandbox(sandbox), before)
        # supplement resolvable source evidence -> re-run on a fresh sandbox
        _update_asset_srefs(staging, "char-retry-ev", [{"source_id": self.source_id}])
        sandbox2 = self._fresh_sandbox("sb_retry_ev2.db")
        before2 = self._snapshot_sandbox(sandbox2)
        r2, code = psf.run_simulation(
            staging_db=staging, sandbox_db=sandbox2, selection_spec="asset_id=char-retry-ev",
            manifest_path=None, expected_revisions=None, environment="sandbox",
            operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(code, psf.EXIT_OK)
        self.assertEqual(r2["candidates"][0]["decision"], "ready")
        self.assertEqual(r2["candidates"][0]["result"], "applied")
        after2 = self._snapshot_sandbox(sandbox2)
        self.assertEqual(after2["name"], "申")  # write happened after supplementing
        self.assertNotEqual(after2, before2)

    def test_blocked_stays_blocked_until_root_fixed(self):
        staging = self._staging_copy("s_retry_kind.db")
        self._make_asset(staging, "w-retry-kind", kind="widget",
                         srefs=[{"source_id": self.source_id}], cand={"name": "酉"})
        sandbox = self._fresh_sandbox("sb_retry_kind1.db")
        before = self._snapshot_sandbox(sandbox)
        r1, _ = psf.run_simulation(
            staging_db=staging, sandbox_db=sandbox, selection_spec="asset_id=w-retry-kind",
            manifest_path=None, expected_revisions=None, environment="sandbox",
            operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(r1["candidates"][0]["decision"], "blocked")
        self.assertEqual(self._snapshot_sandbox(sandbox), before)
        # fix root cause (kind) -> re-run applies
        _update_asset_kind(staging, "w-retry-kind", "character")
        sandbox2 = self._fresh_sandbox("sb_retry_kind2.db")
        r2, code = psf.run_simulation(
            staging_db=staging, sandbox_db=sandbox2, selection_spec="asset_id=w-retry-kind",
            manifest_path=None, expected_revisions=None, environment="sandbox",
            operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(code, psf.EXIT_OK)
        self.assertEqual(r2["candidates"][0]["result"], "applied")

    # ---- auth gate ----

    def test_auth_gate_failure_exit8_no_write(self):
        staging = self._staging_copy("s_auth.db")
        self._make_asset(staging, "char-auth",
                         srefs=[{"source_id": self.source_id}], cand={"name": "戌"})
        sandbox = self._fresh_sandbox("sb_auth.db")
        before = self._snapshot_sandbox(sandbox)
        bad_auth = dict(AUTH); bad_auth["principal_id"] = None
        r, code = psf.run_simulation(
            staging_db=staging, sandbox_db=sandbox, selection_spec="asset_id=char-auth",
            manifest_path=None, expected_revisions=None, environment="sandbox",
            operator="dsh", reason="r", require_schema9=True, **bad_auth)
        self.assertEqual(code, psf.EXIT_AUTH_REJECTED)
        self.assertTrue(r.get("errors"))
        self.assertEqual(self._snapshot_sandbox(sandbox), before)

    # ---- payload unchanged invariant ----

    def test_needs_more_evidence_payload_unchanged_in_staging(self):
        staging = self._staging_copy("s_payload.db")
        cand = {"name": "亥"}
        self._make_asset(staging, "char-payload", srefs=[], cand=cand)
        sandbox = self._fresh_sandbox("sb_payload.db")
        psf.run_simulation(
            staging_db=staging, sandbox_db=sandbox, selection_spec="asset_id=char-payload",
            manifest_path=None, expected_revisions=None, environment="sandbox",
            operator="dsh", reason="r", require_schema9=True, **AUTH)
        with closing(storage.connect(staging, readonly=True)) as db:
            row = db.execute(
                "SELECT candidate_json, original_payload_json FROM staging_asset_revisions r "
                "JOIN staging_assets a ON a.asset_id=r.asset_id WHERE a.asset_id=?",
                ("char-payload",)).fetchone()
        self.assertEqual(json.loads(row["candidate_json"]), cand)
        self.assertEqual(json.loads(row["original_payload_json"]), {"name": "亥"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
