"""U-11 auth contract tests: principal_id format, auth_source enum,
approval_reference status value set, and the simulator auth gate (exit 8).

Covers docs/review/HMS-PARALLEL-012/身份提供方接口合同.md and
角色权限矩阵与审批校验合同.md. Format/enum checks only — no real auth.
"""
import copy
import unittest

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
        src = Path(__file__).resolve().parents[1].parent / "HMS-Temp-Data" / "pilot-001-100" / "data" / "hms.db"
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
