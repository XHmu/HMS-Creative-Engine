"""Verify chapter snapshots using a migrated disposable database."""
from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend.app import main
from backend.app.services import storage
from test_mechanics import request


class CharacterSnapshotTests(unittest.IsolatedAsyncioTestCase):
    async def test_schema6_migration_and_snapshot_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            db = data / "hms.db"
            old_schema = main.SCHEMA.split("CREATE TABLE IF NOT EXISTS character_snapshots", 1)[0]
            with closing(storage.connect(db)) as c, c:
                c.executescript(old_schema)
                c.execute("PRAGMA user_version=6")
            with patch.multiple(main, DATA=data, DB=db, BACKUPS=data/"backups",
                                DATA_MODE="custom", connect=lambda path=db: storage.connect(path)):
                async with main.app.router.lifespan_context(main.app):
                    self.assertEqual((await request("GET", "/api/health"))[1]["schema_version"], 7)
                    with closing(storage.connect(db)) as c, c:
                        c.execute("INSERT INTO attribute_definitions(id,key,name) VALUES ('str','strength','力量')")
                        c.execute("INSERT INTO attribute_definitions(id,key,name) VALUES ('luck','luck','幸运')")
                    _, person = await request("POST", "/api/entities", {
                        "entity_type": "character", "name": "测试人物",
                    })
                    url = "/api/characters/" + person["id"] + "/snapshots"
                    body = {
                        "chapter": 233, "name": "第233章", "total_level": 60,
                        "energy_level": 2140, "free_attribute_points": 0,
                        "expected_version": person["current_version"],
                        "expected_revision": person["revision_token"],
                        "attributes": [
                            {"attribute_id": "str", "status": "known", "value": 83},
                            {"attribute_id": "luck", "status": "unknown"},
                        ],
                    }
                    code, saved = await request("POST", url, body)
                    self.assertEqual(code, 201, saved)
                    self.assertIsNone(saved["attributes"][0]["value"])
                    self.assertEqual((await request("POST", url, {**body, "expected_version": 999}))[0], 409)
                    self.assertEqual((await request("POST", url, {**body, "attributes": [
                        {"attribute_id": "luck", "status": "unknown", "value": 0}
                    ]}))[0], 422)
                    _, exported = await request("GET", "/api/export")
                    code, response = await request("POST", "/api/import", exported, b"confirm=true")
                    self.assertEqual(code, 200, response)
                    _, after = await request("GET", url + "/" + saved["id"])
                    self.assertEqual(after["total_level"], 60)
                    self.assertEqual(after["free_attribute_points"], 0)
                    self.assertEqual(after["attributes"], saved["attributes"])
            backup, = (data/"backups").glob("*pre-upgrade*.db")
            with closing(storage.connect(backup, readonly=True)) as c:
                self.assertEqual(storage.version(c), 6)
