import json, tempfile, unittest, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT.parent / "Assets" / "重要资源" / "HMS-CANON-ASSETS-001.zip"

class CanonAssetsManifestTests(unittest.TestCase):
    def test_required_records_and_full_chapter_coverage(self):
        required = [
            "data/raw_record.jsonl", "data/fact_observation.jsonl",
            "data/source_evidence.jsonl", "data/entity_candidate.jsonl",
            "data/growth_event.jsonl", "data/ability_candidate.jsonl",
            "data/item_candidate.jsonl",
        ]
        with zipfile.ZipFile(ASSETS) as archive:
            prefix = "HMS-CANON-ASSETS-001/"
            names = set(archive.namelist())
            manifest = json.loads(archive.read(prefix + "manifest.json"))
            coverage = json.loads(archive.read(prefix + "chapter_coverage.json"))
            self.assertIsNone(archive.testzip())
            self.assertEqual(manifest["row_count"], 42606)
            self.assertEqual(len(coverage), 1463)
            self.assertEqual([prefix + item for item in required if prefix + item not in names], [])
