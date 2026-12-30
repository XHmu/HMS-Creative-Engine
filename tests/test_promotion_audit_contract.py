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

    def test_canonical_content_hash_stable(self):
        a = {"b": 1, "a": 2, "nested": {"z": 9, "y": 8}}
        b = {"a": 2, "b": 1, "nested": {"y": 8, "z": 9}}
        self.assertEqual(pd.canonical_content_hash(a), pd.canonical_content_hash(b))
        self.assertEqual(len(pd.canonical_content_hash(a)), 64)
        self.assertNotEqual(pd.canonical_content_hash(a), pd.canonical_content_hash({"a": 3}))

    def test_idempotency_key_format(self):
        h = pd.canonical_content_hash({"name": "x"})
        key = pd.idempotency_key("temp", "asset-a1", 3, h)
        self.assertEqual(key, f"temp:asset-a1:3:{h}")

    def test_audit_preview_shape_and_readonly(self):
        h = pd.canonical_content_hash({"name": "x"})
        preview = pd.build_audit_preview(
            audit_id="audit-1", decided_at="2026-12-31T00:00:00+00:00", operator="dsh",
            operator_role=None, environment="temp", asset_id="asset-a1", source_revision=3,
            content_hash=h, idem_key=pd.idempotency_key("temp", "asset-a1", 3, h),
            decision="blocked", reason="missing mapping", source_evidence_confirmed=False,
            target_entity_id=None, registry_version="1.0.0",
            blockers=[{"category": "mapping", "code": "missing_kind_mapping"}],
            decision_codes=["blocked"], formal_schema_version=9, formal_db_identity=None)
        for field in ("audit_id", "decided_at", "operator", "environment", "asset_id",
                      "source_revision", "content_hash", "idempotency_key", "decision",
                      "mapping_registry_version", "blockers_json", "decision_codes_json",
                      "formal_schema_version_at_decision", "dry_run", "result"):
            self.assertIn(field, preview)
        self.assertEqual(preview["dry_run"], 1)
        self.assertEqual(preview["result"], "preview_only")
        self.assertEqual(preview["decision"], "blocked")
        self.assertEqual(preview["source_evidence_confirmed"], 0)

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
            _ = pd.canonical_content_hash({"a": 1})
            with closing(sqlite3.connect(db)) as c:
                after = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertEqual(after, before)
            self.assertNotIn("promotion_audits", after)


if __name__ == "__main__":
    unittest.main(verbosity=2)
