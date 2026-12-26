"""Mechanics integration tests using a disposable SQLite database."""
import asyncio
from contextlib import closing
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend.app import main
from backend.app.services import storage, mechanics


async def request(method, path, body=None, query=b""):
    """Send an ASGI HTTP request without a third-party test client."""
    messages = []
    pending = True

    async def receive():
        nonlocal pending
        if pending:
            pending = False
            return {"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}
        await asyncio.Future()

    async def send(message):
        messages.append(message)

    await main.app({
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1", "method": method, "scheme": "http",
        "path": path, "raw_path": path.encode(), "query_string": query,
        "root_path": "", "server": ("localhost", 80), "client": ("127.0.0.1", 12345),
        "headers": [(b"host", b"localhost"), (b"content-type", b"application/json")],
    }, receive, send)
    data = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
    return messages[0]["status"], json.loads(data)


class MechanicsTests(unittest.IsolatedAsyncioTestCase):
    async def test_migration_growth_and_branch_selection(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            db = data / "hms.db"
            old_schema = main.SCHEMA.split("CREATE TABLE IF NOT EXISTS profession_stages", 1)[0]
            with closing(storage.connect(db)) as connection, connection:
                connection.executescript(old_schema)
                connection.execute("PRAGMA user_version=3")
                connection.execute(
                    "INSERT INTO entities(id,entity_type,name) VALUES ('p','profession','测试职业')"
                )
                connection.execute("INSERT INTO professions(entity_id) VALUES ('p')")
            with patch.multiple(main, DATA=data, DB=db, BACKUPS=data/"backups", DATA_MODE="custom"):
                # The original connect() default argument captured the install's data path.
                with patch.object(main, "connect", lambda path=db: storage.connect(path)):
                    async with main.lifespan(main.app):
                        await self.verify_mechanics()
                    async with main.lifespan(main.app):
                        code, plan = await request("GET", "/api/professions/p/mechanics")
                        self.assertEqual(code, 200, plan)
                        self.assertEqual(len(plan["stages"]), 4)
                        _, legacy = await request("GET", "/api/export")
                        legacy["version"] = 2
                        for table in storage.ALL_ADDED_TABLES:
                            del legacy["tables"][table]
                        code, result = await request("POST", "/api/import", legacy, b"confirm=true")
                        self.assertEqual(code, 200, result)
                        self.assertEqual(await request("GET", "/api/professions/p/mechanics"),
                                         (200, {"stages": [], "transitions": [], "revision": 0}))
            backups = list((data/"backups").glob("*pre-upgrade*.db"))
            self.assertEqual(len(backups), 1)
            with closing(storage.connect(backups[0], readonly=True)) as old:
                self.assertEqual(storage.version(old), 3)
                self.assertEqual(old.execute("SELECT name FROM entities").fetchone()[0], "测试职业")

    def test_profession_profile_edit_and_rollback_preserve_mechanics(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "hms.db"
            with closing(storage.connect(db)) as connection, connection:
                connection.executescript(main.SCHEMA)
                connection.execute("PRAGMA user_version=4")
                connection.execute(
                    "INSERT INTO entities(id,entity_type,name) VALUES ('p','profession','旧职业名')"
                )
                connection.execute("INSERT INTO professions(entity_id,profession_category) VALUES ('p','机械系')")
                connection.execute(
                    "INSERT INTO attribute_definitions(id,key,name) VALUES ('a','test_power','测试属性')"
                )
                connection.execute(
                    "INSERT INTO profession_stages VALUES ('p','root','起始职阶',10)"
                )
                connection.execute(
                    "INSERT INTO profession_stage_growth VALUES ('p','root',1,'a',2.0,NULL)"
                )
                updated = main.Entry(
                    entity_type="profession", name="新职业名",
                    detail={"profession_category": "机械系", "is_advanced": 1},
                )
                main.apply(connection, "p", updated)
                self.assertEqual(connection.execute(
                    "SELECT name FROM profession_stages WHERE profession_id='p'"
                ).fetchone()[0], "起始职阶")
                self.assertEqual(connection.execute(
                    "SELECT amount FROM profession_stage_growth WHERE profession_id='p'"
                ).fetchone()[0], 2.0)

                # The same write path is used by historical rollback.
                rollback = main.Entry(
                    entity_type="profession", name="回滚后的职业名",
                    detail={"profession_category": "机械系", "is_advanced": 0},
                )
                main.apply(connection, "p", rollback)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM profession_stages WHERE profession_id='p'"
                ).fetchone()[0], 1)
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM profession_stage_growth WHERE profession_id='p'"
                ).fetchone()[0], 1)
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])


    async def test_schema_v4_migrates_to_v8_with_empty_mechanics_history(self):
        with tempfile.TemporaryDirectory() as directory:
            data=Path(directory); db=data/"hms.db"
            with closing(storage.connect(db)) as c, c:
                c.executescript(main.SCHEMA)
                c.execute("INSERT INTO entities(id,entity_type,name) VALUES ('p','profession','旧职业')")
                c.execute("INSERT INTO professions(entity_id) VALUES ('p')")
                c.execute("INSERT INTO profession_stages VALUES ('p','root','起始职阶',5)")
                for table in reversed(storage.V8_TABLES):
                    c.execute(f"DROP TABLE {table}")
                c.execute("DROP TABLE snapshot_attribute_values")
                c.execute("DROP TABLE character_snapshots")
                c.execute("DROP TABLE profession_mechanics_versions")
                c.execute("DROP TABLE profession_mechanics_state")
                c.execute("DROP TABLE attribute_definition_sources")
                c.execute("DROP TABLE attribute_definition_metadata")
                c.execute("PRAGMA user_version=4")
            with patch.multiple(main, DATA=data, DB=db, BACKUPS=data/"backups", DATA_MODE="custom"):
                with patch.object(main, "connect", lambda path=db: storage.connect(path)):
                    async with main.lifespan(main.app):
                        with closing(storage.connect(db, readonly=True)) as c:
                            self.assertEqual(storage.version(c),8)
                            self.assertEqual(c.execute("SELECT COUNT(*) FROM profession_stages").fetchone()[0],1)
                            self.assertEqual(c.execute("SELECT COUNT(*) FROM profession_mechanics_versions").fetchone()[0],0)

    def test_history_without_matching_state_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            db=Path(directory)/"hms.db"
            with closing(storage.connect(db)) as c, c:
                c.executescript(main.SCHEMA)
                c.execute("INSERT INTO entities(id,entity_type,name) VALUES ('p','profession','测试职业')")
                c.execute("INSERT INTO professions(entity_id) VALUES ('p')")
                c.execute(
                    "INSERT INTO profession_mechanics_versions(profession_id,revision,plan_json,created_at) VALUES ('p',1,'{}','2026-01-01T00:00:00+00:00')"
                )
                with self.assertRaises(storage.StorageError):
                    mechanics.validate_database(c)

    async def verify_mechanics(self):
        path = "/api/professions/p/mechanics"
        self.assertEqual((await request("GET", "/api/health"))[1]["schema_version"], 8)
        self.assertEqual(await request("GET", path), (200, {"stages": [], "transitions": [], "revision": 0}))
        code, attribute = await request("POST", "/api/mechanics/attributes", {
            "name": "测试属性", "key": "test_power",
        })
        self.assertEqual(code, 201, attribute)
        attribute_id = attribute["id"]
        def growth(level, amount):
            return {"level": level, "attribute_id": attribute_id, "amount": amount}

        plan = {
            "stages": [
                {"stage_key": "root", "name": "起点", "max_level": 2, "growth": [growth(1, 2), growth(2, 3)]},
                {"stage_key": "a", "name": "路线甲", "max_level": 4, "growth": [growth(1, 8)]},
                {"stage_key": "b", "name": "路线乙", "max_level": 3},
                {"stage_key": "c", "name": "路线丙", "max_level": 5},
            ],
            "transitions": [
                {"from_stage": "root", "to_stage": target, "required_level": 2, "choice_group": "specialty"}
                for target in ("a", "b", "c")
            ] + [{"from_stage": "a", "to_stage": "b", "required_level": 1, "choice_group": "specialty"}],
        }
        code, saved = await request("PUT", path, plan)
        self.assertEqual(code, 200, saved)
        self.assertEqual(saved["revision"], 1)
        self.assertEqual((await request("GET", path+"/history"))[1][0]["revision"], 1)
        stale = await request("PUT", path, plan)
        self.assertEqual(stale[0], 409)
        restored = await request("POST", path+"/restore", {"revision":1,"expected_revision":1})
        self.assertEqual(restored[0], 200)
        self.assertEqual(restored[1]["revision"], 2)
        plan = {**plan, "revision": 2}
        preview = path + "/preview"
        root = {"stage_key": "root", "level": 2}
        choice = {"stage_key": "a", "level": 2}
        code, result = await request("POST", preview, {"path": [root, choice]})
        self.assertEqual(code, 200, result)
        self.assertEqual(result["total_level"], 4)
        self.assertEqual(result["known_growth"], {attribute_id: 13})
        self.assertEqual(result["levels_without_growth_data"], [{"stage_key": "a", "level": 2}])
        self.assertEqual(len(result["trace"]), 3)
        self.assertFalse(result["next_transitions"][0]["eligible"])
        for invalid in ([dict(root, level=1), choice], [root, dict(choice, level=5)],
                        [root, choice, {"stage_key": "b", "level": 1}]):
            self.assertEqual((await request("POST", preview, {"path": invalid}))[0], 400)

        plan["transitions"].append({"from_stage": "b", "to_stage": "root", "required_level": 1})
        self.assertEqual((await request("PUT", path, plan))[0], 400)
        plan["transitions"].pop()
        plan["stages"][0]["growth"][0]["attribute_id"] = "missing"
        self.assertEqual((await request("PUT", path, plan))[0], 409)
        self.assertEqual((await request("GET", path))[1]["revision"], 2)

        code, exported = await request("GET", "/api/export")
        self.assertEqual((code, exported["version"]), (200, 7))
        code, result = await request("POST", "/api/import", exported, b"confirm=true")
        self.assertEqual(code, 200, result)
        self.assertEqual((await request("GET", path))[1]["revision"], 2)
