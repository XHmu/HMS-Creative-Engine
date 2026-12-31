from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]

class TemporaryEntryTests(unittest.TestCase):
    def test_temp_entry_uses_isolated_data_dir(self):
        content = (ROOT / "start_temp.bat").read_text(encoding="utf-8")
        self.assertIn("HMS_DATA_DIR", content)
        self.assertIn('HMS_ENVIRONMENT=temp', content)
        self.assertIn("Runtime\\DevData", content)
        self.assertIn("launcher.py", content)
        self.assertNotIn("\\data\\hms.db", content.lower())
        self.assertNotIn("prepare_shared_data.py", content)

