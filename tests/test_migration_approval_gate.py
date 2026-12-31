"""Q-U12-2 approval_reference tool-gate tests for migrate_promotion_audits.

Verifies the CLI entry (``main``) records and requires an ``approval_reference``:
missing/empty → rejected with EXIT_APPROVAL + Chinese message before any connect;
safety rejection (protected path) takes priority over the approval gate; a
``drill:<标识>`` reference is accepted for temp drills and recorded as kind
``drill`` (not formal approval). The production / shared DB is never connected.
"""
import hashlib
import io
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stderr
from pathlib import Path

from backend.app.core.config import PROJECT_ROOT, shared_data_dir
from tools.migrate_promotion_audits import (
    ApprovalReferenceMissing, DRILL_REFERENCE_PREFIX, EXIT_APPROVAL, EXIT_OK,
    EXIT_SAFETY, _require_approval_reference, backup_and_drill, main, migrate,
)


def _snapshot(path: Path) -> dict:
    return {"size": path.stat().st_size, "mtime": path.stat().st_mtime,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def _build_minimal_formal(path: Path) -> None:
    """A formal-compatible DB needs at least an ``entities`` table for the drill."""
    with closing(sqlite3.connect(path)) as c:
        c.execute("PRAGMA user_version = 8")
        c.execute("CREATE TABLE entities(id TEXT PRIMARY KEY, name TEXT NOT NULL)")
        c.execute("INSERT INTO entities(id, name) VALUES ('e1', 'alpha')")
        c.commit()


def _tables(path: Path) -> set[str]:
    with closing(sqlite3.connect(path)) as c:
        return {r[0] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}


class ApprovalGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._tmp.name)
        cls.base = cls.root / "base_formal.db"
        _build_minimal_formal(cls.base)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _fresh_target(self, name: str) -> Path:
        target = self.root / name
        target.write_bytes(self.base.read_bytes())
        return target

    def _run_main(self, argv: list[str]) -> tuple[int, str]:
        buf = io.StringIO()
        with redirect_stderr(buf):
            rc = main(argv)
        return rc, buf.getvalue()

    # --- missing / empty reference rejected before connect ---

    def test_main_migrate_requires_approval_reference(self):
        target = self._fresh_target("need_ref.db")
        before = _snapshot(target)
        rc, err = self._run_main(["--target-db", str(target), "--quiet"])
        self.assertEqual(rc, EXIT_APPROVAL)
        self.assertIn("approval_reference", err)
        # target never connected / mutated
        self.assertEqual(_snapshot(target), before)
        self.assertNotIn("promotion_audits", _tables(target))

    def test_main_drill_requires_approval_reference(self):
        target = self._fresh_target("drill_need_ref.db")
        rc, err = self._run_main(["--target-db", str(target), "--drill", "--quiet"])
        self.assertEqual(rc, EXIT_APPROVAL)
        self.assertIn("approval_reference", err)

    def test_main_whitespace_only_reference_rejected(self):
        target = self._fresh_target("ws_ref.db")
        rc, err = self._run_main(
            ["--target-db", str(target), "--quiet", "--approval-reference", "   "])
        self.assertEqual(rc, EXIT_APPROVAL)
        self.assertIn("approval_reference", err)

    def test_require_approval_reference_helper(self):
        with self.assertRaises(ApprovalReferenceMissing):
            _require_approval_reference(None)
        with self.assertRaises(ApprovalReferenceMissing):
            _require_approval_reference("  ")
        self.assertEqual(_require_approval_reference("owner-v1"), "owner-v1")

    # --- valid references accepted and recorded ---

    def test_main_migrate_with_formal_reference_succeeds(self):
        target = self._fresh_target("ok_ref.db")
        rc, _ = self._run_main(
            ["--target-db", str(target), "--quiet",
             "--approval-reference", "owner-approval-v1-2026-12-31-winX-rollbackY"])
        self.assertEqual(rc, EXIT_OK)
        self.assertIn("promotion_audits", _tables(target))

    def test_library_records_formal_reference_kind(self):
        target = self._fresh_target("lib_formal.db")
        result = migrate(target, approval_reference="owner-approval-v1")
        self.assertEqual(result["status"], "applied")
        self.assertEqual(result["approval_reference"], "owner-approval-v1")
        self.assertEqual(result["approval_reference_kind"], "formal")

    def test_main_drill_with_drill_reference_succeeds(self):
        target = self._fresh_target("drill_ok.db")
        before = _tables(target)
        rc, _ = self._run_main(
            ["--target-db", str(target), "--drill", "--quiet",
             "--approval-reference", "drill:phase11-same-structure"])
        self.assertEqual(rc, EXIT_OK)
        # drill restores baseline: promotion_audits gone after restore
        self.assertEqual(_tables(target), before)
        self.assertNotIn("promotion_audits", _tables(target))

    def test_drill_reference_recorded_as_drill_kind_not_formal(self):
        target = self._fresh_target("drill_kind.db")
        ref = f"{DRILL_REFERENCE_PREFIX}phase11"
        result = backup_and_drill(target, approval_reference=ref)
        self.assertEqual(result["status"], "restored")
        self.assertEqual(result["approval_reference"], ref)
        self.assertEqual(result["approval_reference_kind"], "drill")

    # --- safety priority: protected path rejected before approval gate ---

    def test_safety_rejection_takes_priority_over_approval(self):
        # path under the protected shared data dir (need not exist) is rejected
        # with EXIT_SAFETY even when a valid approval reference is supplied.
        protected = shared_data_dir(PROJECT_ROOT) / "gate_test_not_exist.db"
        rc, err = self._run_main(
            ["--target-db", str(protected), "--approval-reference", "owner-x"])
        self.assertEqual(rc, EXIT_SAFETY)
        self.assertNotEqual(rc, EXIT_APPROVAL)
        self.assertIn("安全拒绝", err)


if __name__ == "__main__":
    unittest.main(verbosity=2)
