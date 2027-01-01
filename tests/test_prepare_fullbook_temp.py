import os, sqlite3, sys, tempfile, unittest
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
        c.execute("INSERT INTO staging_assets VALUES (?,?)", ("a_1", "{}"))
        c.execute("INSERT INTO staging_asset_revisions VALUES (?,?,?)", ("a_1", 1, "unreviewed"))
        c.execute("PRAGMA user_version=9")
        c.commit()


class PrepareFullbookTempTests(unittest.TestCase):
    def test_refuses_target_inside_formal_shared_dir(self):
        with tempfile.TemporaryDirectory() as d:
            formal = Path(d) / "data"
            with patch.object(prep, "shared_data_dir", lambda root=None: formal):
                with self.assertRaises(ValueError):
                    prep.prepare(output=formal / "hms.db")

    def test_already_prepared_is_noop_and_preserves_revisions(self):
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "hms.db"
            _make_schema9_with_asset(db)
            before = db.read_bytes()
            report = prep.prepare(output=db)
            self.assertEqual(report["action"], "already_prepared")
            self.assertEqual(report["schema_version"], 9)
            self.assertEqual(report["staging_assets"], 1)
            self.assertEqual(report["revisions"], 1)
            self.assertEqual(db.read_bytes(), before)

    def test_refuses_to_overwrite_populated_database(self):
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "hms.db"
            with closing(_connect(db)) as c:
                c.execute("CREATE TABLE entities(id TEXT)")
                c.execute("INSERT INTO entities VALUES (?)", ("e_1",))
                c.execute("PRAGMA user_version=8")
                c.commit()
            before = db.read_bytes()
            with self.assertRaises(FileExistsError):
                prep.prepare(output=db)
            self.assertEqual(db.read_bytes(), before)

    def test_empty_placeholder_is_moved_aside_then_built(self):
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "hms.db"
            with closing(_connect(db)) as c:
                c.execute("CREATE TABLE entities(id TEXT)")
                c.execute("PRAGMA user_version=8")
                c.commit()
            marker = db.read_bytes()

            def fake_preview(asset_zip, output):
                with closing(_connect(output)) as c:
                    c.execute("CREATE TABLE staging_assets(asset_id TEXT)")
                    c.execute("INSERT INTO staging_assets VALUES (?)", ("a_1",))
                    c.execute("PRAGMA user_version=9")
                    c.commit()
                return {"records": 1, "integrity_check": "ok"}

            with patch.object(prep.preview, "preview", fake_preview):
                report = prep.prepare(output=db)
            self.assertEqual(report["action"], "built")
            self.assertEqual(report["schema_version"], 9)
            self.assertEqual(report["staging_assets"], 1)
            backups = list(Path(d).glob("hms.db.empty-backup-*"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_bytes(), marker)

    def test_refuses_when_target_has_active_wal(self):
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "hms.db"
            Path(str(db) + "-wal").write_text("x")
            with self.assertRaises(RuntimeError):
                prep.prepare(output=db)


if __name__ == "__main__":
    unittest.main()
