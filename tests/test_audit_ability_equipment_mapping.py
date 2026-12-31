import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "audit_ability_equipment_mapping.py"

class MappingAuditTests(unittest.TestCase):
    def test_json_reports_mapping_gaps_without_inventing_values(self):
        records = [{"id": "s", "name": "测试能力", "kind": "skill", "source_type": "canon", "subject": "人物", "detail": {"quality": "灰", "power": 0}}]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "records.json"
            path.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
            result = subprocess.run([sys.executable, str(TOOL), "--json", str(path)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
        report = json.loads(result.stdout)
        codes = {item["code"] for item in report["findings"]}
        self.assertIn("holder_without_acquisition_evidence", codes)
        self.assertIn("quality_raw_missing", codes)
        self.assertIn("possible_unknown_as_zero", codes)
        self.assertEqual(report["records"], 1)

if __name__ == "__main__": unittest.main()
