"""Temp-library migration drill tests for promotion_audits (contract §5.2).

Builds a throwaway formal-compatible Schema 9 DB from the pilot fixture and
drives ``tools.migrate_promotion_audits`` to verify: table creation + structure,
idempotency, failure rollback (no half table), and that the production / source
databases are never touched. The production database is only ever opened
read-only to assert it is unchanged; the drill tool refuses protected paths
before connecting.
"""
import hashlib
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from backend.app.core.config import PROJECT_ROOT, shared_data_dir
from backend.app.services import storage
from tools.migrate_schema9_temp import copy_and_migrate
from tools.migrate_promotion_audits import (
    EXPECTED_COLUMNS, EXPECTED_INDEXES, MIGRATION_VERSION,
    MigrationError, MigrationSafetyError, backup_and_drill, migrate,
)

SOURCE = Path(__file__).resolve().parents[1].parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"
PROD_DB = shared_data_dir(PROJECT_ROOT) / "hms.db"


def _snapshot(path: Path) -> dict:
    return {"size": path.stat().st_size, "mtime": path.stat().st_mtime,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


class PromotionAuditsMigrationDrillTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._tmp.name)
        cls.base_formal = cls.root / "base_formal.db"
        copy_and_migrate(SOURCE, cls.base_formal, include_staging=False)
        cls.source_snap = _snapshot(SOURCE)
        cls.prod_snap = _snapshot(PROD_DB) if PROD_DB.is_file() else None

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _fresh_target(self, name: str) -> Path:
        target = self.root / name
        shutil.copyfile(self.base_formal, target)
        return target

    def _tables(self, path: Path) -> set[str]:
        with closing(storage.connect(path, readonly=True)) as c:
            return {r[0] for r in c.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}

    def test_migration_creates_table_and_structure(self):
        target = self._fresh_target("create.db")
        result = migrate(target)
        self.assertEqual(result["status"], "applied")
        self.assertEqual(result["migration_version"], MIGRATION_VERSION)
        with closing(storage.connect(target, readonly=True)) as c:
            cols = {r["name"] for r in c.execute("PRAGMA table_info(promotion_audits)")}
            self.assertEqual(cols, set(EXPECTED_COLUMNS))
            sql = c.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='promotion_audits'"
            ).fetchone()[0]
            self.assertIn("UNIQUE (environment, asset_id, source_revision, content_hash)", sql)
            idx = {r[0] for r in c.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='promotion_audits'")}
            self.assertTrue(EXPECTED_INDEXES <= idx)
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(c.execute("PRAGMA foreign_key_check").fetchall(), [])
            row = c.execute("SELECT version FROM promotion_audit_migrations WHERE version=?",
                            (MIGRATION_VERSION,)).fetchone()
            self.assertIsNotNone(row)

    def test_migration_idempotent(self):
        target = self._fresh_target("idem.db")
        r1 = migrate(target)
        r2 = migrate(target)
        self.assertEqual(r1["status"], "applied")
        self.assertEqual(r2["status"], "already_applied")
        # structure still valid, no duplicate-index error
        with closing(storage.connect(target, readonly=True)) as c:
            cols = {r["name"] for r in c.execute("PRAGMA table_info(promotion_audits)")}
            self.assertEqual(cols, set(EXPECTED_COLUMNS))
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_failure_rollback_leaves_no_half_table(self):
        target = self._fresh_target("rollback.db")
        before = self._tables(target)
        with self.assertRaises(RuntimeError):
            migrate(target, _inject_failure=True)
        after = self._tables(target)
        self.assertEqual(after, before)  # no promotion_audits, no migration meta
        self.assertNotIn("promotion_audits", after)
        self.assertNotIn("promotion_audit_migrations", after)
        # target is still a valid formal-compatible db
        with closing(storage.connect(target, readonly=True)) as c:
            self.assertIn("entities", after)
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_target_must_be_formal_compatible(self):
        empty = self.root / "empty.db"
        with closing(sqlite3.connect(empty)) as c:
            c.execute("CREATE TABLE foo(x)"); c.commit()
        with self.assertRaises(MigrationError):
            migrate(empty)
        self.assertNotIn("promotion_audits", self._tables(empty))

    def test_protected_path_rejected_before_connect(self):
        # any path under the shared data dir is rejected before connecting, even
        # if it does not exist
        with self.assertRaises(MigrationSafetyError):
            migrate(PROD_DB)
        with self.assertRaises(MigrationSafetyError):
            migrate(shared_data_dir(PROJECT_ROOT) / "does_not_exist.db")
        if self.prod_snap is not None:
            self.assertEqual(_snapshot(PROD_DB), self.prod_snap)

    def test_production_and_source_untouched(self):
        prod_before = _snapshot(PROD_DB) if PROD_DB.is_file() else None
        src_before = _snapshot(SOURCE)
        target = self._fresh_target("untouched.db")
        migrate(target)
        self.assertEqual(_snapshot(SOURCE), src_before)
        if prod_before is not None:
            self.assertEqual(_snapshot(PROD_DB), prod_before)
            # production DB must not have gained the table (read-only assertion)
            with closing(storage.connect(PROD_DB, readonly=True)) as c:
                names = {r[0] for r in c.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='promotion_audits'")}
            self.assertEqual(names, set())

    def test_drill_target_cleaned_up_by_caller(self):
        # the temp target used by this test class lives under a TemporaryDirectory
        # that is removed in tearDownClass; assert the file existed during the test
        target = self._fresh_target("cleanup.db")
        self.assertTrue(target.is_file())
        migrate(target)
        self.assertIn("promotion_audits", self._tables(target))

    def test_backup_and_drill_restores_to_baseline(self):
        target = self._fresh_target("drill.db")
        before_tables = self._tables(target)
        result = backup_and_drill(target)
        self.assertEqual(result["status"], "restored")
        # after restore: promotion_audits gone, table set back to baseline,
        # existing data fingerprint unchanged (drill asserts this internally)
        self.assertNotIn("promotion_audits", self._tables(target))
        self.assertNotIn("promotion_audit_migrations", self._tables(target))
        self.assertEqual(self._tables(target), before_tables)
        self.assertEqual(result["restored"]["tables"], result["baseline"]["tables"])
        self.assertEqual(result["restored"]["data_fingerprint"],
                         result["baseline"]["data_fingerprint"])
        self.assertEqual(result["post_migration"]["user_version"],
                         result["baseline"]["user_version"])

    def test_drill_post_migration_adds_only_new_tables(self):
        target = self._fresh_target("drillpost.db")
        result = backup_and_drill(target)
        post = result["post_migration"]
        baseline = result["baseline"]
        self.assertEqual(set(post["tables"]),
                         set(baseline["tables"]) | {"promotion_audits", "promotion_audit_migrations"})
        # existing tables: row counts and data fingerprints unchanged by migration
        for t in baseline["tables"]:
            self.assertEqual(post["row_counts"][t], baseline["row_counts"][t], t)
            self.assertEqual(post["data_fingerprint"][t], baseline["data_fingerprint"][t], t)

    def test_drill_injected_failure_rolls_back_no_half(self):
        target = self._fresh_target("drillfail.db")
        before = self._tables(target)
        result = backup_and_drill(target, _inject_failure=True)
        self.assertEqual(result["status"], "rolled_back")
        self.assertEqual(self._tables(target), before)
        self.assertNotIn("promotion_audits", self._tables(target))

    def test_drill_corrupt_backup_refused_and_target_not_garbage(self):
        target = self._fresh_target("drillcorrupt.db")
        result = backup_and_drill(target, _corrupt_backup=True)
        self.assertEqual(result["status"], "restore_skipped_corrupt_backup")
        # target retains the post-migration state (not overwritten with garbage)
        self.assertIn("promotion_audits", self._tables(target))
        with closing(storage.connect(target, readonly=True)) as c:
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_drill_protected_path_rejected_before_connect(self):
        with self.assertRaises(MigrationSafetyError):
            backup_and_drill(PROD_DB)
        with self.assertRaises(MigrationSafetyError):
            backup_and_drill(shared_data_dir(PROJECT_ROOT) / "nope.db")

    def test_drill_production_untouched(self):
        prod_before = _snapshot(PROD_DB) if PROD_DB.is_file() else None
        target = self._fresh_target("drillprod.db")
        backup_and_drill(target)
        if prod_before is not None:
            self.assertEqual(_snapshot(PROD_DB), prod_before)
            with closing(storage.connect(PROD_DB, readonly=True)) as c:
                names = {r[0] for r in c.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='promotion_audits'")}
            self.assertEqual(names, set())


if __name__ == "__main__":
    unittest.main(verbosity=2)
