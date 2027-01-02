"""Targeted tests for HMS-DATA-ENGINE-005 Task B (TRAE).

Verifies the candidate character mapping committed into the isolated TRAE dev
database: idempotency on re-run, foreign-key integrity, and that the existing
v2/v1 read endpoints surface the mapped candidate narrative events,
possessions and snapshots for 韩萧.

The fixture is a throwaway copy of Runtime/DevData/TRAE/hms.db (which already
holds the committed mapping); the formal data/hms.db is never touched. If the
TRAE database is absent the suite skips rather than failing in environments
where Task B mapping has not been materialized.
"""
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import main
from backend.app.core.config import workspace_root
from backend.app.services import storage
from backend.app.services import candidate_character_mapping as ccm

TRAE_DB = workspace_root() / "Runtime" / "DevData" / "TRAE" / "hms.db"
HANXIAO = "韩萧"


def _copy_db(target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(TRAE_DB, target)
    return target


@unittest.skipUnless(TRAE_DB.is_file(), f"TRAE mapped database not found: {TRAE_DB}")
class CandidateMappingIdempotencyTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Path(self._tmp.name) / "hms.db"
        _copy_db(self.db)

    def tearDown(self):
        self._tmp.cleanup()

    def test_rerun_is_idempotent_and_fk_clean(self):
        with closing(storage.connect(self.db)) as c, c:
            before = ccm.run_mapping(c)
        self.assertEqual(before["db_counts"]["fk_violations"], 0, "FK violations before re-run")
        counts_before = dict(before["db_counts"])
        written_before = {
            k: before[k] for k in before
            if k.endswith("_written") or k.endswith("_resolved")
        }

        with closing(storage.connect(self.db)) as c, c:
            after = ccm.run_mapping(c)
        self.assertEqual(after["db_counts"]["fk_violations"], 0, "FK violations after re-run")
        for k, v in written_before.items():
            self.assertEqual(after[k], 0, f"re-run wrote new rows for {k}: {after[k]}")
        self.assertEqual(after["db_counts"], counts_before, "db row counts changed on re-run")


@unittest.skipUnless(TRAE_DB.is_file(), f"TRAE mapped database not found: {TRAE_DB}")
class CandidateMappingHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.data_dir = Path(cls._tmp.name)
        cls.db = cls.data_dir / "hms.db"
        _copy_db(cls.db)
        with closing(storage.connect(cls.db)) as c:
            row = c.execute(
                "SELECT id FROM entities WHERE entity_type='character' AND canon_status='proposed' AND name=?",
                (HANXIAO,)).fetchone()
        assert row is not None, f"{HANXIAO} candidate entity missing in TRAE DB"
        cls.eid = row[0]
        cls._patches = [
            patch.object(main, "DATA", cls.data_dir),
            patch.object(main, "DB", cls.db),
            patch.object(main, "BACKUPS", cls.data_dir / "backups"),
            patch.object(main, "DATA_MODE", "custom"),
            patch.object(main, "connect", lambda path=None: storage.connect(cls.db)),
            patch.object(main, "check", lambda connection: None),
            patch.object(main, "repair_legacy", lambda connection: None),
        ]
        for p in cls._patches:
            p.start()
        cls.client = TestClient(main.app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        for p in cls._patches:
            p.stop()
        cls._tmp.cleanup()

    def test_v2_narrative_events_return_candidate_rows(self):
        r = self.client.get(f"/api/v2/characters/{self.eid}/narrative-events?limit=200")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertGreater(body["total"], 0)
        self.assertGreater(len(body["items"]), 0)
        sample = body["items"][0]
        self.assertEqual(sample["review_status"], "unreviewed")
        self.assertEqual(sample["continuity_id"], "cont_temp_candidates")
        self.assertTrue(any(p["entity_id"] == self.eid for p in sample["participants"]))

    def test_v2_narrative_possessions_return_candidate_instances(self):
        r = self.client.get(f"/api/v2/characters/{self.eid}/narrative-possessions")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertGreater(len(body["instances"]), 0)
        for inst in body["instances"]:
            self.assertEqual(inst["identity_status"], "candidate")
            self.assertEqual(inst["character_id"], self.eid)

    def test_v1_snapshots_and_timeline_expose_candidate_character(self):
        snap = self.client.get(f"/api/characters/{self.eid}/snapshots")
        self.assertEqual(snap.status_code, 200)
        self.assertGreater(len(snap.json()), 0)
        tl = self.client.get(f"/api/characters/{self.eid}/timeline")
        self.assertEqual(tl.status_code, 200)
        body = tl.json()
        self.assertEqual(body["character_id"], self.eid)
        self.assertGreater(len(body["snapshots"]), 0)


if __name__ == "__main__":
    unittest.main()
