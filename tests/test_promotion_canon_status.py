"""U-13 canon_status state-machine tests.

Covers docs/review/HMS-PARALLEL-012/canon-status-状态机合同.md:
legal transitions pass, illegal transitions are blocked (not auto-advanced),
unknown values rejected, and the sandbox projection changes canon_status only
on a legal requested transition (never auto-advances to another state).
"""
import inspect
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

SOURCE = Path(__file__).resolve().parents[1].parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"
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


class CanonStatusAuthoritativeGraphTests(unittest.TestCase):
    """Phase-13 authoritative transition graph (ChatGPT decision)."""

    ALL = ("verified", "inferred", "proposed", "disputed", "deprecated")

    # Expected legal targets per current state (identity included).
    EXPECTED = {
        "proposed": {"proposed", "inferred", "verified", "disputed"},
        "inferred": {"inferred", "verified", "disputed"},
        "verified": {"verified", "disputed", "deprecated"},
        "disputed": {"disputed", "verified", "deprecated"},
        "deprecated": {"deprecated"},
    }

    def test_graph_constant_matches_contract(self):
        self.assertEqual(pcs.CANON_STATUS_TRANSITIONS, self.EXPECTED)

    def test_graph_contained_in_declared_status_enum(self):
        # no enum drift: every key/value in the graph is a declared STATUS value
        values = pcs.canon_status_values()
        self.assertTrue(values, "registry STATUS enum must be declared")
        for current, targets in pcs.CANON_STATUS_TRANSITIONS.items():
            self.assertIn(current, values)
            for t in targets:
                self.assertIn(t, values)

    def test_every_legal_edge_passes(self):
        for current, targets in self.EXPECTED.items():
            for proposed in targets:
                self.assertTrue(
                    pcs.is_legal_canon_status_transition(current, proposed),
                    f"{current} -> {proposed} must be legal")
                self.assertIsNone(
                    pcs.canon_status_transition_error(current, proposed))

    def test_every_illegal_edge_blocked(self):
        for current in self.ALL:
            for proposed in self.ALL:
                legal = proposed in self.EXPECTED[current]
                self.assertEqual(
                    pcs.is_legal_canon_status_transition(current, proposed), legal,
                    f"{current} -> {proposed} legality mismatch")
                if not legal:
                    self.assertIsNotNone(
                        pcs.canon_status_transition_error(current, proposed),
                        f"{current} -> {proposed} must produce an error")

    def test_specific_illegal_edges(self):
        # decision-explicit blocked edges
        for current, proposed in (
            ("proposed", "deprecated"),
            ("inferred", "proposed"),
            ("inferred", "deprecated"),
            ("verified", "proposed"),
            ("verified", "inferred"),
            ("disputed", "proposed"),
            ("disputed", "inferred"),
            ("deprecated", "proposed"),
            ("deprecated", "inferred"),
            ("deprecated", "verified"),
            ("deprecated", "disputed"),
        ):
            self.assertFalse(
                pcs.is_legal_canon_status_transition(current, proposed),
                f"{current} -> {proposed} must be blocked")
            self.assertIsNotNone(pcs.canon_status_transition_error(current, proposed))

    def test_deprecated_is_terminal(self):
        for proposed in self.ALL:
            if proposed == "deprecated":
                self.assertTrue(pcs.is_legal_canon_status_transition("deprecated", proposed))
            else:
                self.assertFalse(pcs.is_legal_canon_status_transition("deprecated", proposed))

    def test_no_proposed_change_is_legal_from_any_state(self):
        for current in self.ALL:
            self.assertTrue(pcs.is_legal_canon_status_transition(current, None))
            self.assertIsNone(pcs.canon_status_transition_error(current, None))


class CanonStatusApprovalLinkageDraftTests(unittest.TestCase):
    """Phase-15 draft role/approval_reference linkage matrix (contract-only).

    The draft matrix is documented in
    docs/review/HMS-PARALLEL-015/canon_status-证据与审批联动矩阵.md §4.1 and
    anchored in code as CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL_DRAFT. It is
    DRAFT / NOT ENFORCED pending owner confirmation: the enforcement placeholder
    CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL must stay empty so existing
    dry-run / sandbox behavior is unchanged.
    """

    def test_enforcement_placeholder_is_empty(self):
        # Not enforced: no transition may block on approval until confirmed.
        self.assertEqual(pcs.CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL, frozenset())

    def test_draft_matrix_is_populated(self):
        self.assertTrue(pcs.CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL_DRAFT)

    def test_draft_edges_are_all_legal_transitions(self):
        # Sanity: the draft only references edges that are legal in the
        # authoritative graph (it must not propose approving an illegal edge).
        for current, proposed in pcs.CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL_DRAFT:
            self.assertTrue(
                pcs.is_legal_canon_status_transition(current, proposed),
                f"draft edge {current!r} -> {proposed!r} must be a legal transition")
            allowed = pcs.CANON_STATUS_TRANSITIONS.get(current, set())
            self.assertIn(proposed, allowed)

    def test_draft_matrix_does_not_affect_legality_check(self):
        # is_legal_canon_status_transition must ignore the draft matrix entirely:
        # a draft-requiring edge is legal purely on the value graph.
        for current, proposed in pcs.CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL_DRAFT:
            self.assertTrue(pcs.is_legal_canon_status_transition(current, proposed))
            self.assertIsNone(pcs.canon_status_transition_error(current, proposed))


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

    def test_status_transition_without_source_evidence_blocked(self):
        # Phase-13 contract: a canon_status change requires evidence. Evidence =
        # candidate source/provenance refs that exist & resolve. A candidate
        # requesting a (otherwise legal) transition but carrying no source refs
        # is blocked upstream (no_source_evidence) and canon_status is unchanged.
        allowed = pcs.CANON_STATUS_TRANSITIONS.get(self.current_status, set())
        legal = next((s for s in allowed if s != self.current_status), self.current_status)
        staging = self._staging_copy("cs_noev_staging.db")
        with closing(sqlite3.connect(staging)) as db:
            _insert_asset(db, "a" * 64, "char-cs-noev", "cn", {"name": "辛"}, [])  # no source evidence
            _insert_rev(db, "char-cs-noev", 1, {"name": "辛", "canon_status": legal}, "accepted", "ok")
            db.execute("INSERT INTO staging_entity_resolutions(asset_id,revision,role,position,original_label,target_entity_id,status,reason) VALUES(?,?,?,?,?,?,?,?)",
                       ("char-cs-noev", 1, "primary", 0, "辛", self.entity_id, "confirmed", "match"))
            db.commit()
        sandbox = self._fresh_sandbox("cs_noev_sandbox.db")
        before = self._canon_status(sandbox)
        r, code = psf.run_simulation(staging_db=staging, sandbox_db=sandbox,
                                     selection_spec="asset_id=char-cs-noev", manifest_path=None,
                                     expected_revisions=None, environment="sandbox",
                                     operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(code, psf.EXIT_OK)
        cand = r["candidates"][0]
        # 缺证据 → 不写入（锁定决策语义为 needs_more_evidence，可补充证据后重试；
        # net 效果为 blocked from applying）。见 docs/review/HMS-PARALLEL-013 合同 §3。
        self.assertEqual(cand["decision"], "needs_more_evidence")
        self.assertEqual(cand["result"], "not_applied")
        self.assertTrue(any(b["code"] == "no_source_evidence" for b in cand["blockers"]),
                        "missing source evidence must block a status-change candidate")
        # 不写入、不自动推进：canon_status 保持不变
        self.assertEqual(self._canon_status(sandbox), before)

    def test_draft_approval_requiring_transition_applies_without_enforcement(self):
        # Phase-15 invariant: the draft role/approval_reference linkage matrix is
        # NOT enforced. A transition that the draft proposes to require an
        # approved approval_reference (e.g. disputed->verified, verified->
        # deprecated) must still apply in the sandbox when evidence is sufficient,
        # because enforcement is disabled (CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL
        # is empty). This locks that dry-run / sandbox pass behavior is unchanged.
        draft = pcs.CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL_DRAFT
        target = next((p for c, p in draft if c == self.current_status), None)
        if target is None:
            self.skipTest(f"no draft approval-requiring edge from current={self.current_status}")
        staging = self._staging_copy("cs_draft_staging.db")
        with closing(sqlite3.connect(staging)) as db:
            _insert_asset(db, "a" * 64, "char-cs-draft", "cd", {"name": "壬"},
                          [{"source_id": self.source_id}])
            _insert_rev(db, "char-cs-draft", 1, {"name": "壬", "canon_status": target},
                        "accepted", "ok")
            db.execute(
                "INSERT INTO staging_entity_resolutions(asset_id,revision,role,position,"
                "original_label,target_entity_id,status,reason) VALUES(?,?,?,?,?,?,?,?)",
                ("char-cs-draft", 1, "primary", 0, "壬", self.entity_id, "confirmed", "match"))
            db.commit()
        sandbox = self._fresh_sandbox("cs_draft_sandbox.db")
        r, code = psf.run_simulation(staging_db=staging, sandbox_db=sandbox,
                                     selection_spec="asset_id=char-cs-draft", manifest_path=None,
                                     expected_revisions=None, environment="sandbox",
                                     operator="dsh", reason="r", require_schema9=True, **AUTH)
        self.assertEqual(code, psf.EXIT_OK)
        cand = r["candidates"][0]
        # No approval enforcement: legal + sufficient evidence -> ready/applied.
        self.assertEqual(cand["decision"], "ready")
        self.assertEqual(cand["result"], "applied")
        # Writes the candidate-requested value (no auto-advance), proving the
        # draft matrix did not block it.
        self.assertEqual(self._canon_status(sandbox), target)


class Phase16DecisionContractTests(unittest.TestCase):
    """Phase-16 (HMS-PARALLEL-016): lock Q9-Q14 decisions at the contract/
    constant layer and prove the behavior layer is NOT enabled."""

    # --- Q9: matrix confirmed (6 edges), enforcement placeholder stays empty ---
    def test_q9_matrix_confirmed_six_edges(self):
        self.assertTrue(pcs.APPROVAL_LINKAGE_MATRIX_CONFIRMED)
        self.assertEqual(pcs.CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL_DRAFT, frozenset({
            ("proposed", "verified"), ("inferred", "verified"),
            ("verified", "disputed"), ("verified", "deprecated"),
            ("disputed", "verified"), ("disputed", "deprecated"),
        }))
        # NOT enabled: enforcement placeholder stays empty.
        self.assertEqual(pcs.CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL, frozenset())

    # --- Q10: confirmed classification ---
    def test_q10_classification(self):
        expected = {
            "missing": "needs_more_evidence",
            "pending": "needs_more_evidence",
            "rejected": "blocked",
            "revoked": "blocked",
            "insufficient_permission": "blocked",
            "same_identity_review_execute": "blocked",
        }
        self.assertEqual(pcs.APPROVAL_REFERENCE_CLASSIFICATION, expected)

    # --- Q11 (A): general evidence caliber, no per-transition refinement ---
    def test_q11_evidence_caliber_general(self):
        self.assertEqual(pcs.EVIDENCE_CALIBER_DECISION, "general")

    # --- Q12 (A): approval_reference status set NOT expanded ---
    def test_q12_statuses_not_expanded(self):
        from backend.app.services import promotion_auth as pa
        self.assertEqual(pa.APPROVAL_REFERENCE_STATUSES,
                         ("pending", "approved", "rejected", "revoked"))

    # --- Q13 (A): external query NOT enabled ---
    def test_q13_external_query_disabled(self):
        self.assertFalse(pcs.EXTERNAL_QUERY_ENABLED)

    # --- Q14: fail-closed classification + no-cache/single-query/timeout-reject ---
    def test_q14_fail_closed_classification(self):
        self.assertEqual(pcs.EXTERNAL_QUERY_CLASSIFICATION["pending"], "needs_more_evidence")
        self.assertEqual(pcs.EXTERNAL_QUERY_CLASSIFICATION["approved"], "pass")
        for k in ("rejected", "revoked", "timeout", "unreachable",
                  "parse_failure", "window_mismatch", "identity_mismatch"):
            self.assertEqual(pcs.EXTERNAL_QUERY_CLASSIFICATION[k], "blocked", k)
        self.assertEqual(pcs.EXTERNAL_QUERY_CACHING_DECISION, "no_cache")
        self.assertEqual(pcs.EXTERNAL_QUERY_MODE_DECISION, "single_query")
        self.assertEqual(pcs.EXTERNAL_QUERY_TIMEOUT_POLICY, "reject")

    # --- Behavior layer NOT enabled: no new blockers in the decision map ---
    def test_q10_q14_not_enforced_no_new_blockers(self):
        from backend.app.services import promotion_decisions as pd
        codes = {code for (_cat, code) in pd.BLOCKER_TO_DECISION}
        for code in codes:
            self.assertNotIn("approval_reference", code)
            self.assertNotIn("external_query", code)

    # --- Behavior layer NOT enabled: legality check ignores all phase-16 consts ---
    def test_legality_check_ignores_phase16_constants(self):
        src = inspect.getsource(pcs.is_legal_canon_status_transition)
        for name in ("APPROVAL_LINKAGE_MATRIX_CONFIRMED", "APPROVAL_REFERENCE_CLASSIFICATION",
                     "EXTERNAL_QUERY_CLASSIFICATION", "CANON_STATUS_TRANSITIONS_REQUIRING_APPROVAL_DRAFT",
                     "EVIDENCE_CALIBER_DECISION", "EXTERNAL_QUERY_ENABLED"):
            self.assertNotIn(name, src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
