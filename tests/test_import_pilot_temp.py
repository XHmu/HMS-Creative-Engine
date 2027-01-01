import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "import_pilot_temp.py"
from tools.import_pilot_temp import publish_files

class PilotImportPublicationTests(unittest.TestCase):
    def package(self, root, complete=True):
        package = root / "package"
        for batch, prefix in (("001-050", "pilot_001-050_V2"), ("051-100", "pilot_051-100")):
            folder = package / batch / prefix
            folder.mkdir(parents=True)
            names = {
                ("pilot_v2_001-050.jsonl" if batch == "001-050" else "pilot_051-100.jsonl"): [],
                ("character_snapshots.jsonl" if batch == "001-050" else "character_snapshots_051-100.jsonl"): ([{"snapshot_id":"snap-1","character_id":"char-1","chapter":1,"character_name":"Test"}] if batch == "001-050" else []),
                ("growth_events.jsonl" if batch == "001-050" else "growth_events_051-100.jsonl"): [],
                ("profession_paths.jsonl" if batch == "001-050" else "profession_paths_051-100.jsonl"): [],
                ("skills.jsonl" if batch == "001-050" else "skills_051-100.jsonl"): [],
                ("equipment.jsonl" if batch == "001-050" else "equipment_051-100.jsonl"): [],
            }
            for name, rows in names.items():
                if complete or name.startswith("pilot_v2"):
                    (folder / name).write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
        return package

    def run_import(self, package, data):
        return subprocess.run([sys.executable, str(SCRIPT), str(package), str(data)], cwd=ROOT, capture_output=True, text=True)

    def test_first_and_repeat_import_publish_real_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); package = self.package(root); data = root / "pilot-001-100" / "data"
            result = self.run_import(package, data)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((data / "hms.db").exists())
            self.assertFalse((data / "hms.db.importing").exists())
            self.assertTrue((data / "pilot_raw_records.jsonl").exists())
            result = self.run_import(package, data)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(list((data / "backups").glob("hms-pilot-pre-import-*.db")))

    def test_failed_import_preserves_existing_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); package = self.package(root, complete=False); data = root / "pilot-001-100" / "data"
            data.mkdir(parents=True); db = data / "hms.db"
            connection = sqlite3.connect(db)
            connection.execute("create table marker(value text)"); connection.execute("insert into marker values ('before')")
            connection.commit(); connection.close()
            before = db.read_bytes(); result = self.run_import(package, data)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(db.read_bytes(), before)
            self.assertFalse((data / "hms.db.importing").exists())

    def test_publish_failure_restores_database_and_both_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for existing in ("hms.db", "pilot_raw_records.jsonl", "pilot_conflicts.json"):
                (root / existing).write_text("old-" + existing, encoding="utf-8")
            candidate = root / "hms.db.importing"; raw = root / "pilot_raw_records.jsonl.importing"; conflicts = root / "pilot_conflicts.json.importing"
            candidate.write_text("new-db", encoding="utf-8"); raw.write_text("new-raw", encoding="utf-8"); conflicts.write_text("new-conflicts", encoding="utf-8")
            original_replace = __import__("tools.import_pilot_temp", fromlist=["os"]).os.replace
            failed = {"value": False}
            def replace(source, target):
                if str(target).endswith("pilot_conflicts.json") and not failed["value"]:
                    failed["value"] = True
                    raise OSError("injected publication failure")
                return original_replace(source, target)
            with patch("tools.import_pilot_temp.os.replace", side_effect=replace):
                with self.assertRaises(OSError):
                    publish_files(candidate, root / "hms.db", raw, root / "pilot_raw_records.jsonl", conflicts, root / "pilot_conflicts.json")
            for name in ("hms.db", "pilot_raw_records.jsonl", "pilot_conflicts.json"):
                self.assertEqual((root / name).read_text(encoding="utf-8"), "old-" + name)

    def test_rollback_continues_and_retains_failed_recovery_material(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for existing in ("hms.db", "pilot_raw_records.jsonl", "pilot_conflicts.json"):
                (root / existing).write_text("old-" + existing, encoding="utf-8")
            candidate = root / "hms.db.importing"; raw = root / "pilot_raw_records.jsonl.importing"; conflicts = root / "pilot_conflicts.json.importing"
            candidate.write_text("new-db", encoding="utf-8"); raw.write_text("new-raw", encoding="utf-8"); conflicts.write_text("new-conflicts", encoding="utf-8")
            module = __import__("tools.import_pilot_temp", fromlist=["os"])
            original_replace = module.os.replace
            def replace(source, target):
                if str(target).endswith("pilot_conflicts.json"):
                    raise OSError("injected publication failure")
                if str(source).endswith("pilot_raw_records.jsonl.rollback"):
                    raise OSError("injected persistent restore failure")
                return original_replace(source, target)
            with patch("tools.import_pilot_temp.os.replace", side_effect=replace):
                with self.assertRaisesRegex(RuntimeError, "rollback materials retained"):
                    publish_files(candidate, root / "hms.db", raw, root / "pilot_raw_records.jsonl", conflicts, root / "pilot_conflicts.json")
            self.assertEqual((root / "hms.db").read_text(encoding="utf-8"), "old-hms.db")
            self.assertEqual((root / "pilot_raw_records.jsonl").read_text(encoding="utf-8"), "new-raw")
            self.assertTrue((root / "pilot_raw_records.jsonl.rollback").exists())

    def test_rejected_target_does_not_delete_preexisting_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); data = root / "unsafe" / "not-data"; data.mkdir(parents=True)
            candidate = data / "hms.db.importing"; candidate.write_text("keep", encoding="utf-8")
            result = self.run_import(root / "missing-package", data)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(candidate.read_text(encoding="utf-8"), "keep")
