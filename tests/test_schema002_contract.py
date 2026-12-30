import os, subprocess, sys, tempfile, unittest, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ZIP = ROOT.parent / "Assets" / "重要资源" / "HMS-SCHEMA-002.zip"

class Schema002ContractTests(unittest.TestCase):
    def test_reference_verifier_accepts_current_schema_in_memory(self):
        with tempfile.TemporaryDirectory() as folder:
            extract = Path(folder) / "schema"
            extract.mkdir()
            with zipfile.ZipFile(SCHEMA_ZIP) as archive:
                archive.extractall(extract)
            verifier = extract / "HMS-SCHEMA-002" / "verify_reference.py"
            env = {**os.environ, "PYTHONUTF8": "1"}
            result = subprocess.run(
                [sys.executable, str(verifier), str(ROOT / "backend" / "schema.sql")],
                capture_output=True, text=True, encoding="utf8", env=env,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("26 catalog additions", result.stdout)
