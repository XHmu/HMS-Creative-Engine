import json, subprocess, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT.parent / "Staging" / "batches" / "pilot-001-100" / "HMS-PILOT-001-100-完整数据交付包"

class PilotQualityToolTests(unittest.TestCase):
    def run_tool(self, name, *args):
        result = subprocess.run([sys.executable, str(ROOT / "tools" / name), *map(str, args)], cwd=ROOT, capture_output=True, text=True, check=True)
        return json.loads(result.stdout)

    def test_preview_preserves_batch_counts_and_conflicts(self):
        report = self.run_tool("preview_pilot_import.py", PACKAGE)
        self.assertEqual(report["totals"], {"main":597,"snapshot":18,"growth":73,"profession":34,"skill":79,"equipment":101})
        self.assertEqual(set(report["profession_conflicts"]), {"CLS-AGENT", "CLS-JIXIE-XUETU"})
        self.assertEqual(report["batches"]["001-050"]["main_manual_review"], 14)
        self.assertEqual(report["batches"]["051-100"]["main_manual_review"], 5)
        self.assertEqual(report["field_structure_differences"]["skill"]["status"], "manual_review")
        self.assertEqual(report["resolution_policy"]["preserve_raw_records"], True)
        self.assertEqual(report["association_quality"]["skill_profession"]["status"], "unknown/not_provided")
        self.assertEqual(report["association_quality"]["equipment_profession"]["status"], "unknown/not_provided")
        self.assertEqual(report["batches"]["001-050"]["profession_manual_review"], 2)

    def test_validate_reports_unknown_instances_as_not_provided(self):
        db = ROOT.parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"
        report = self.run_tool("validate_pilot_temp.py", db)
        self.assertEqual(report["integrity_check"], "ok")
        self.assertEqual(report["foreign_key_violations"], 0)
        self.assertEqual(report["mapping_quality"]["character_skill_instances"]["status"], "not_provided_by_delivery_package")
        self.assertEqual(report["mapping_quality"]["skill_source_linked"], 79)

    def test_cli_missing_inputs_fail_without_disclosing_real_paths(self):
        missing_db = subprocess.run([sys.executable, str(ROOT / "tools" / "validate_pilot_temp.py"), str(ROOT / "missing-temp.db")], cwd=ROOT, capture_output=True, text=True)
        self.assertNotEqual(missing_db.returncode, 0)
        self.assertIn("temporary database not found", missing_db.stderr + missing_db.stdout)
        missing_package = subprocess.run([sys.executable, str(ROOT / "tools" / "preview_pilot_import.py"), str(ROOT / "missing-pilot-package")], cwd=ROOT, capture_output=True, text=True)
        self.assertNotEqual(missing_package.returncode, 0)
        self.assertIn("preview package directory not found", missing_package.stderr + missing_package.stdout)

if __name__ == "__main__": unittest.main()
