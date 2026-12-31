"""U-11 auth contract tests: principal_id format, auth_source enum,
approval_reference status value set, and the simulator auth gate (exit 8).

Covers docs/review/HMS-PARALLEL-012/身份提供方接口合同.md and
角色权限矩阵与审批校验合同.md. Format/enum checks only — no real auth.
"""
import copy
import inspect
import unittest
from pathlib import Path

from backend.app.services import promotion_mapping as pm
from backend.app.services import promotion_auth as pa
import tools.promote_staging_to_formal as psf


GOOD_AUTH = dict(principal_id="u123", role="promotion_approver", auth_source="feishu",
                 authenticated_at="2026-12-31T00:00:00+00:00", approval_reference="APP-1")


class AuthContractTests(unittest.TestCase):
    def test_registry_declares_auth_source_enum(self):
        enums = pm.load()["enums"]
        self.assertIn("AUTH_SOURCE", enums)
        entry = enums["AUTH_SOURCE"]
        self.assertEqual(entry["version"], "1.0.0")
        self.assertEqual(entry["normalization"], "exact")
        self.assertEqual(entry["unknown_value_failure_behavior"], "block")
        self.assertIn("feishu", entry["values"])
        self.assertIn(entry["source_ref"], pm.load()["sources"])

    def test_registry_rejects_incomplete_auth_source(self):
        reg = pm.load()
        bad = copy.deepcopy(reg)
        bad["enums"]["AUTH_SOURCE"].pop("values")
        with self.assertRaises(pm.RegistryError):
            pm._validate(bad)

    def test_principal_id_format(self):
        for ok in ("u123", "user.name-1", "oidc:sub:9f", "a" * 128):
            self.assertIsNone(pa.principal_id_error(ok), ok)
        for bad in ("a", "bad id!", "x" * 129, "", "  "):
            self.assertIsNotNone(pa.principal_id_error(bad), bad)
        self.assertIsNone(pa.principal_id_error(None))  # absent handled by presence gate

    def test_auth_source_enum_unknown_rejected(self):
        self.assertIsNone(pa.auth_source_error("feishu"))
        self.assertIsNone(pa.auth_source_error("oidc"))
        self.assertIsNotNone(pa.auth_source_error("ldap"))
        self.assertIsNotNone(pa.auth_source_error(""))

    def test_approval_reference_status_values(self):
        self.assertEqual(pa.APPROVAL_REFERENCE_STATUSES,
                         ("pending", "approved", "rejected", "revoked"))
        for ok in pa.APPROVAL_REFERENCE_STATUSES:
            self.assertIsNone(pa.approval_reference_status_error(ok))
        self.assertIsNotNone(pa.approval_reference_status_error("expired"))

    def test_role_matrix_contract_constants(self):
        # Phase-13 finalized minimal separation-of-duties matrix (decision #2).
        # Contract-only: roles are NOT enabled/enforced until auth is approved;
        # these constants just lock the declared matrix in code.
        self.assertEqual(pa.ROLES, ("viewer", "reviewer", "executor", "admin"))
        self.assertEqual(set(pa.ROLE_PERMISSION_MATRIX), set(pa.ROLES))
        for role, perms in pa.ROLE_PERMISSION_MATRIX.items():
            self.assertTrue(perms["read"], f"{role} must be able to read")
        # separation of duties: reviewer cannot execute; executor cannot review
        self.assertFalse(pa.ROLE_PERMISSION_MATRIX["reviewer"]["execute_migration"])
        self.assertFalse(pa.ROLE_PERMISSION_MATRIX["executor"]["confirm_review"])
        self.assertFalse(pa.ROLE_PERMISSION_MATRIX["executor"]["submit_review"])
        # admin alone may manage config / revoke approvals
        self.assertTrue(pa.ROLE_PERMISSION_MATRIX["admin"]["manage_config"])
        self.assertTrue(pa.ROLE_PERMISSION_MATRIX["admin"]["revoke_approval"])
        for role in ("viewer", "reviewer", "executor"):
            self.assertFalse(pa.ROLE_PERMISSION_MATRIX[role]["revoke_approval"])

    def test_validate_auth_fields_accepts_good(self):
        errs = psf._validate_auth_fields(**GOOD_AUTH, require_all=True)
        self.assertEqual(errs, [])

    def test_validate_auth_fields_rejects_unknown_auth_source(self):
        bad = dict(GOOD_AUTH, auth_source="ldap")
        errs = psf._validate_auth_fields(**bad, require_all=False)
        self.assertTrue(any("AUTH_SOURCE" in e for e in errs), errs)

    def test_validate_auth_fields_rejects_bad_principal_id(self):
        bad = dict(GOOD_AUTH, principal_id="bad id!")
        errs = psf._validate_auth_fields(**bad, require_all=False)
        self.assertTrue(any("principal_id" in e for e in errs), errs)

    def test_validate_auth_fields_require_all_missing(self):
        errs = psf._validate_auth_fields(principal_id=None, role=None, auth_source=None,
                                         authenticated_at=None, approval_reference=None,
                                         require_all=True)
        self.assertTrue(errs)

    def test_dry_run_surfaces_auth_format_errors_non_blocking(self):
        # build_report includes auth.validation_errors but still returns EXIT_OK
        # (format-only, non-blocking) for an unknown auth_source.
        import tempfile
        from pathlib import Path
        from backend.app.services import storage
        from tools.migrate_schema9_temp import copy_and_migrate
        src = Path(__file__).resolve().parents[1].parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"
        with tempfile.TemporaryDirectory() as tmp:
            staging = Path(tmp) / "staging.db"
            copy_and_migrate(src, staging, include_staging=True)
            report, code = psf.build_report(
                staging_db=staging, formal_db=None, selection_spec="asset_id=char-ready",
                manifest_path=None, operator="dsh", reason="r", expected_revisions=None,
                require_schema9=True, principal_id="u123", role="promotion_approver",
                auth_source="ldap", authenticated_at="2026-12-31T00:00:00+00:00",
                approval_reference="APP-1")
            self.assertEqual(code, psf.EXIT_OK)
            self.assertTrue(report["auth"]["validation_errors"])


class Phase16DecisionContractTests(unittest.TestCase):
    """Phase-16 (HMS-PARALLEL-016): lock the finalized Q1-Q15 decisions at the
    contract/constant layer and prove the behavior layer is NOT enabled.

    Each assertion either (a) locks a contract-only constant's value, or (b)
    proves no behavior changed (format/gate behavior unchanged, no validation
    path reads the new constants, no new enforcement gate added).
    """

    # --- Q1 (A5): no authoritative provider specified; auth stays abstract ---
    def test_q1_no_provider_bound_auth_stays_abstract(self):
        # No concrete AuthProvider adapter is bound; auth_source stays abstract.
        src = Path(pa.__file__).read_text(encoding="utf-8")
        self.assertNotIn("class AuthProvider", src)
        enums = pm.load()["enums"]
        self.assertEqual(enums["AUTH_SOURCE"]["unknown_value_failure_behavior"], "block")

    # --- Q2 (B2): principal_id namespace decision recorded, behavior unchanged ---
    def test_q2_namespace_decision_recorded(self):
        self.assertEqual(pa.PRINCIPAL_ID_NAMESPACE_DECISION, "{auth_source}:{native_id}")

    def test_q2_pattern_unchanged_and_accepts_prefixed_ids(self):
        self.assertEqual(pa.PRINCIPAL_ID_PATTERN.pattern, r"^[A-Za-z0-9_.:-]{2,128}$")
        for ok in ("feishu:ou_xxx", "oidc:sub:9f", "internal:u123"):
            self.assertIsNone(pa.principal_id_error(ok), ok)
        # behavior unchanged: bad format still rejected
        self.assertIsNotNone(pa.principal_id_error("bad id!"))

    # --- Q4 (D3): adapter passthrough, no internal retry ---
    def test_q4_retry_policy_passthrough(self):
        self.assertEqual(pa.AUTH_RETRY_POLICY_DECISION, "passthrough")

    # --- Q5 (E1): AUTH_SOURCE value set unchanged, matches registry ---
    def test_q5_value_set_decision_matches_registry(self):
        self.assertEqual(pa.AUTH_SOURCE_VALUE_SET_DECISION,
                         frozenset({"oidc", "saml", "feishu", "internal", "external"}))
        self.assertEqual(pa.auth_source_allowed_values(), pa.AUTH_SOURCE_VALUE_SET_DECISION)

    # --- Q7: ROLES declared up front, marked contract_only ---
    def test_q7_roles_declared_contract_only(self):
        self.assertEqual(pa.ROLES_DECLARATION_PHASE, "contract_only")
        self.assertEqual(pa.ROLES, ("viewer", "reviewer", "executor", "admin"))

    # --- Q8a: revocation takes effect immediately ---
    def test_q8a_revocation_immediate(self):
        self.assertEqual(pa.REVOCATION_PROPAGATION_DECISION, "immediate")

    # --- Q8b: audit write failure is fail-closed ---
    def test_q8b_audit_fail_closed(self):
        self.assertEqual(pa.AUDIT_WRITE_FAILURE_POLICY, "fail_closed")

    # --- Q12 (A): approval_reference status value set NOT expanded ---
    def test_q12_statuses_unchanged(self):
        self.assertEqual(pa.APPROVAL_REFERENCE_STATUSES,
                         ("pending", "approved", "rejected", "revoked"))

    # --- Behavior layer NOT enabled: new constants not read by validation ---
    def test_phase16_constants_not_used_in_validation(self):
        const_names = [
            "PRINCIPAL_ID_NAMESPACE_DECISION", "AUTH_RETRY_POLICY_DECISION",
            "AUTH_SOURCE_VALUE_SET_DECISION", "ROLES_DECLARATION_PHASE",
            "REVOCATION_PROPAGATION_DECISION", "AUDIT_WRITE_FAILURE_POLICY",
        ]
        for fn in (pa.principal_id_error, pa.auth_source_error,
                   pa.approval_reference_status_error):
            src = inspect.getsource(fn)
            for name in const_names:
                self.assertNotIn(name, src, f"{fn.__name__} must not read {name}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
