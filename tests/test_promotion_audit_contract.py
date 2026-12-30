"""Contract-consistency tests for decision codes + promotion_audits preview.

Covers docs/review/HMS-PARALLEL-005/审计与决策码-合同.md §4/§6:
 - decision code enum is the locked set
 - blocker→decision mapping matches the contract table
 - needs_more_evidence and blocked never overlap for the same blocker
 - aggregation precedence: blocked > revision_conflict > needs_more_evidence > already_applied > ready
 - canonical content hash is stable (key order / whitespace invariant)
 - idempotency_key format
 - audit preview shape matches the promotion_audits contract (dry_run=1, result=preview_only, never persisted)
"""
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from backend.app.services import promotion_decisions as pd


class DecisionContractTests(unittest.TestCase):
    def test_decision_enum_locked(self):
        self.assertEqual(pd.DECISION_CODES,
                         {"ready", "needs_more_evidence", "blocked", "revision_conflict", "already_applied"})

    def test_blocker_mapping_matches_contract(self):
        expected = {
            ("review_status", "disposition_not_accepted"): "blocked",
            ("missing", "accepted_reason_blank"): "blocked",
            ("missing", "no_source_evidence"): "needs_more_evidence",
            ("source_evidence", "source_ref_unresolvable"): "needs_more_evidence",
            ("source_evidence", "source_evidence_unrelatable"): "needs_more_evidence",
            ("target_entity", "no_confirmed_target"): "blocked",
            ("target_entity", "multiple_confirmed_targets"): "blocked",
            ("mapping", "missing_kind_mapping"): "blocked",
            ("mapping", "unmapped_field"): "blocked",
            ("mapping", "registry_invalid"): "blocked",
            ("schema_incompatible", "formal_target_not_ready"): "blocked",
            ("conflict", "revision_conflict"): "revision_conflict",
        }
        for key, code in expected.items():
            self.assertEqual(pd.BLOCKER_TO_DECISION.get(key), code, f"{key} -> {code}")

    def test_needs_more_evidence_and_blocked_not_interchangeable(self):
        evidence_only = pd.decision_codes_for_blockers([
            {"category": "missing", "code": "no_source_evidence"},
            {"category": "source_evidence", "code": "source_ref_unresolvable"},
        ])
        self.assertIn("needs_more_evidence", evidence_only)
        self.assertNotIn("blocked", evidence_only)

        blocked_only = pd.decision_codes_for_blockers([
            {"category": "mapping", "code": "missing_kind_mapping"},
            {"category": "target_entity", "code": "no_confirmed_target"},
            {"category": "review_status", "code": "disposition_not_accepted"},
        ])
        self.assertIn("blocked", blocked_only)
        self.assertNotIn("needs_more_evidence", blocked_only)

    def test_aggregation_precedence(self):
        self.assertEqual(pd.review_decision(["blocked", "needs_more_evidence"]), "blocked")
        self.assertEqual(pd.review_decision(["revision_conflict", "needs_more_evidence"]), "revision_conflict")
        self.assertEqual(pd.review_decision(["needs_more_evidence"]), "needs_more_evidence")
        self.assertEqual(pd.review_decision([]), "ready")
        self.assertEqual(pd.review_decision([], already_applied=True), "already_applied")
        self.assertEqual(pd.review_decision(["blocked"], already_applied=True), "blocked")

    def _hash(self, normalized, original, *, rid="hms-staging-to-formal-mapping", ver="1.1.0"):
        return pd.canonical_content_hash(registry_id=rid, registry_version=ver,
                                         normalized_candidate=normalized, original_payload=original)

    def test_canonical_content_hash_key_order_invariant(self):
        a = {"b": 1, "a": 2, "nested": {"z": 9, "y": 8}}
        b = {"a": 2, "b": 1, "nested": {"y": 8, "z": 9}}
        self.assertEqual(self._hash(a, {"k": 1}), self._hash(b, {"k": 1}))
        self.assertEqual(len(self._hash(a, {})), 64)
        self.assertNotEqual(self._hash(a, {}), self._hash({"a": 3}, {}))

    def test_canonical_content_hash_excludes_source_revision(self):
        h = self._hash({"name": "x"}, {"orig": 1})
        # source_revision is not an input to the content hash; it only varies the idempotency key
        k1 = pd.idempotency_key("temp", "a", 1, h)
        k2 = pd.idempotency_key("temp", "a", 2, h)
        self.assertNotEqual(k1, k2)
        self.assertEqual(k1.split(":")[-1], h)
        self.assertEqual(k2.split(":")[-1], h)

    def test_canonical_content_hash_includes_registry_version(self):
        self.assertNotEqual(self._hash({"name": "x"}, {}, ver="1.1.0"),
                            self._hash({"name": "x"}, {}, ver="1.0.0"))

    def test_canonical_content_hash_includes_original_payload(self):
        self.assertEqual(self._hash({"name": "x"}, {"orig": 1}),
                         self._hash({"name": "x"}, {"orig": 1}))
        self.assertNotEqual(self._hash({"name": "x"}, {"orig": 1}),
                            self._hash({"name": "x"}, {"orig": 2}))

    def test_compute_candidate_hash_normalizes_and_binds_registry(self):
        from backend.app.services import promotion_decisions as pd
        h1, err1 = pd.compute_candidate_content_hash("character", {"name": " 甲 "}, {"orig": 1})
        h2, err2 = pd.compute_candidate_content_hash("character", {"name": "甲"}, {"orig": 1})
        self.assertEqual(err1, [])
        self.assertEqual(err2, [])
        self.assertEqual(h1, h2)  # strip makes them equal

    def test_compute_candidate_hash_reports_normalization_errors(self):
        h, err = pd.compute_candidate_content_hash("skill", {"max_level": -1}, {})
        self.assertTrue(any(e["code"] == "normalization_failed" for e in err), err)
        self.assertEqual(len(h), 64)  # hash still computable for reporting

    def test_idempotency_key_format(self):
        h = self._hash({"name": "x"}, {})
        key = pd.idempotency_key("temp", "asset-a1", 3, h)
        self.assertEqual(key, f"temp:asset-a1:3:{h}")

    def test_audit_preview_shape_and_readonly(self):
        h = self._hash({"name": "x"}, {})
        preview = pd.build_audit_preview(
            audit_id="audit-1", decided_at="2026-12-31T00:00:00+00:00", operator="dsh",
            operator_role=None, environment="temp", asset_id="asset-a1", source_revision=3,
            content_hash=h, idem_key=pd.idempotency_key("temp", "asset-a1", 3, h),
            decision="blocked", reason="missing mapping", source_evidence_confirmed=False,
            target_entity_id=None, registry_version="1.1.0",
            blockers=[{"category": "mapping", "code": "missing_kind_mapping"}],
            decision_codes=["blocked"], formal_schema_version=9, formal_db_identity=None,
            mapping_registry_id="hms-staging-to-formal-mapping",
            principal_id="u123", role="promotion_approver", auth_source="feishu",
            authenticated_at="2026-12-31T00:00:00+00:00", approval_reference="APPROVAL-1")
        for field in ("audit_id", "decided_at", "operator", "environment", "asset_id",
                      "source_revision", "content_hash", "idempotency_key", "decision",
                      "mapping_registry_id", "mapping_registry_version", "blockers_json",
                      "decision_codes_json", "formal_schema_version_at_decision", "dry_run",
                      "result", "principal_id", "role", "auth_source", "authenticated_at",
                      "approval_reference"):
            self.assertIn(field, preview)
        self.assertEqual(preview["dry_run"], 1)
        self.assertEqual(preview["result"], "preview_only")
        self.assertEqual(preview["decision"], "blocked")
        self.assertEqual(preview["source_evidence_confirmed"], 0)
        self.assertEqual(preview["principal_id"], "u123")
        self.assertEqual(preview["mapping_registry_id"], "hms-staging-to-formal-mapping")

    def test_no_promotion_audits_table_created(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "x.db"
            with closing(sqlite3.connect(db)) as c:
                c.execute("CREATE TABLE entities(id TEXT PRIMARY KEY)"); c.commit()
            with closing(sqlite3.connect(db)) as c:
                before = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            # exercising the whole decision pipeline must not create any table
            _ = pd.decision_codes_for_blockers([{"category": "mapping", "code": "unmapped_field"}])
            _ = pd.review_decision(["blocked"])
            _ = self._hash({"a": 1}, {})
            with closing(sqlite3.connect(db)) as c:
                after = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertEqual(after, before)
            self.assertNotIn("promotion_audits", after)


if __name__ == "__main__":
    unittest.main(verbosity=2)
