import contextlib
import io
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import prepare_fullbook_temp as prep


def _connect(path):
    c = sqlite3.connect(str(path)); c.row_factory = sqlite3.Row; return c


def _make_schema9_with_asset(path):
    with closing(_connect(path)) as c:
        c.execute("CREATE TABLE staging_assets(asset_id TEXT, original_payload_json TEXT)")
        c.execute("CREATE TABLE staging_asset_revisions(asset_id TEXT, revision INTEGER, disposition TEXT)")
        c.execute("CREATE TABLE entities(id TEXT)")
        c.execute("INSERT INTO staging_assets VALUES (?,?)", ("a_1", "{}"))
        c.execute("INSERT INTO staging_asset_revisions VALUES (?,?,?)", ("a_1", 1, "unreviewed"))
        c.execute("PRAGMA user_version=9")
        c.commit()


class PrepareFullbookTempTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.asset = Path(self._tmp.name) / "fake-assets.zip"
        self.asset.write_bytes(b"not-read-by-patched-expected")

    def _patch_small_contract(self, expected, stack):
        stack.enter_context(patch.object(prep.storage, "SCHEMA9_TEMP_TABLE_COUNT", 3))
        stack.enter_context(patch.object(prep, "_expected_records", lambda _zip: expected))

    def test_refuses_target_inside_formal_shared_dir(self):
        formal = Path(self._tmp.name) / "data"
        with patch.object(prep, "shared_data_dir", lambda root=None: formal):
            with self.assertRaises(ValueError):
                prep.prepare(output=formal / "hms.db", asset_zip=self.asset)

    def test_missing_database_is_built(self):
        db = Path(self._tmp.name) / "hms.db"

        def fake_preview(asset_zip, output):
            _make_schema9_with_asset(Path(output))
            return {"records": 1, "integrity_check": "ok"}

        with contextlib.ExitStack() as stack:
            self._patch_small_contract(1, stack)
            stack.enter_context(patch.object(prep.preview, "preview", fake_preview))
            report = prep.prepare(output=db, asset_zip=self.asset)
        self.assertEqual(report["action"], "built")
        self.assertTrue(report["start_allowed"])
        self.assertEqual(report["schema_version"], 9)
        self.assertEqual(report["staging_assets"], 1)
        self.assertEqual(report["revisions"], 1)
        self.assertEqual(report["records"], 1)

    def test_full_schema9_is_noop_and_preserves_revisions(self):
        db = Path(self._tmp.name) / "hms.db"
        _make_schema9_with_asset(db)
        before = db.read_bytes()
        with contextlib.ExitStack() as stack:
            self._patch_small_contract(1, stack)
            report = prep.prepare(output=db, asset_zip=self.asset)
        self.assertEqual(report["action"], "already_prepared")
        self.assertEqual(report["state"], "full_schema9")
        self.assertTrue(report["start_allowed"])
        self.assertEqual(report["schema_version"], 9)
        self.assertEqual(report["staging_assets"], 1)
        self.assertEqual(report["revisions"], 1)
        self.assertEqual(db.read_bytes(), before)

    def test_partial_schema9_is_preserved_and_warned_not_backfilled(self):
        db = Path(self._tmp.name) / "hms.db"
        _make_schema9_with_asset(db)
        before = db.read_bytes()
        with contextlib.ExitStack() as stack:
            self._patch_small_contract(42606, stack)
            report = prep.prepare(output=db, asset_zip=self.asset)
        self.assertEqual(report["action"], "partial_preserved")
        self.assertEqual(report["state"], "partial_schema9")
        self.assertTrue(report["start_allowed"])
        self.assertEqual(report["staging_assets"], 1)
        self.assertIn("不自动补录", report["message"])
        self.assertEqual(db.read_bytes(), before)

    def test_old_version_database_is_preserved_not_migrated(self):
        db = Path(self._tmp.name) / "hms.db"
        with closing(_connect(db)) as c:
            c.execute("CREATE TABLE entities(id TEXT)")
            c.execute("INSERT INTO entities VALUES (?)", ("e_1",))
            c.execute("PRAGMA user_version=8")
            c.commit()
        before = db.read_bytes()
        with contextlib.ExitStack() as stack:
            self._patch_small_contract(42606, stack)
            report = prep.prepare(output=db, asset_zip=self.asset)
        self.assertEqual(report["action"], "incompatible_preserved")
        self.assertEqual(report["state"], "unsupported_version_8")
        self.assertFalse(report["start_allowed"])
        self.assertEqual(db.read_bytes(), before)
        self.assertEqual(list(Path(self._tmp.name).glob("hms.db.empty-backup-*")), [])

    def test_empty_placeholder_is_preserved_not_replaced(self):
        db = Path(self._tmp.name) / "hms.db"
        with closing(_connect(db)) as c:
            c.execute("CREATE TABLE entities(id TEXT)")
            c.execute("PRAGMA user_version=8")
            c.commit()
        before = db.read_bytes()
        with contextlib.ExitStack() as stack:
            self._patch_small_contract(42606, stack)
            report = prep.prepare(output=db, asset_zip=self.asset)
        self.assertFalse(report["start_allowed"])
        self.assertEqual(db.read_bytes(), before)
        self.assertEqual(list(Path(self._tmp.name).glob("hms.db.empty-backup-*")), [])

    def test_empty_schema9_placeholder_is_preserved(self):
        db = Path(self._tmp.name) / "hms.db"
        with closing(_connect(db)) as c:
            c.execute("CREATE TABLE staging_assets(asset_id TEXT)")
            c.execute("CREATE TABLE staging_asset_revisions(asset_id TEXT)")
            c.execute("CREATE TABLE entities(id TEXT)")
            c.execute("PRAGMA user_version=9")
            c.commit()
        before = db.read_bytes()
        with contextlib.ExitStack() as stack:
            self._patch_small_contract(42606, stack)
            report = prep.prepare(output=db, asset_zip=self.asset)
        self.assertEqual(report["action"], "incompatible_preserved")
        self.assertEqual(report["state"], "empty_schema9")
        self.assertFalse(report["start_allowed"])
        self.assertEqual(db.read_bytes(), before)

    def test_unrecognized_file_is_preserved(self):
        db = Path(self._tmp.name) / "hms.db"
        db.write_text("not a sqlite database", encoding="utf-8")
        before = db.read_bytes()
        with contextlib.ExitStack() as stack:
            self._patch_small_contract(42606, stack)
            report = prep.prepare(output=db, asset_zip=self.asset)
        self.assertEqual(report["action"], "incompatible_preserved")
        self.assertEqual(report["state"], "unreadable")
        self.assertFalse(report["start_allowed"])
        self.assertEqual(db.read_bytes(), before)

    def test_refuses_when_target_has_active_wal(self):
        db = Path(self._tmp.name) / "hms.db"
        Path(str(db) + "-wal").write_text("x")
        with self.assertRaises(RuntimeError):
            prep.prepare(output=db, asset_zip=self.asset)

    def test_cli_exits_nonzero_for_preserved_incompatible_database(self):
        db = Path(self._tmp.name) / "hms.db"
        with closing(_connect(db)) as c:
            c.execute("PRAGMA user_version=8")
            c.commit()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.ExitStack() as stack:
            self._patch_small_contract(42606, stack)
            stack.enter_context(patch.object(sys, "argv", ["prepare_fullbook_temp.py", "--output", str(db), "--asset-zip", str(self.asset)]))
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            code = prep.main()
        self.assertEqual(code, 2)
        self.assertIn("incompatible_preserved", out.getvalue())
        self.assertIn("保留原文件", err.getvalue())

    def test_start_temp_always_checks_existing_library_and_reuses_start_bat_dependency_checks(self):
        content = (ROOT / "start_temp.bat").read_text(encoding="utf-8")
        self.assertIn("tools\\prepare_fullbook_temp.py", content)
        self.assertNotIn('if not exist "%HMS_DATA_DIR%\\hms.db"', content)
        self.assertIn("pip install -r backend\\requirements.txt", content)
        self.assertIn("fastapi,uvicorn,pydantic", content)


if __name__ == "__main__":
    unittest.main()
