import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "import_pilot_temp.py"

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
