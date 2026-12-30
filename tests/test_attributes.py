"""Schema v6 attribute dictionary API and evidence tests; temporary database only."""
import asyncio
import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from backend.app import main
from backend.app.services import storage
from tests.test_mechanics import request


class AttributeDictionaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_create_update_archive_and_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            db = data / "hms.db"
            with closing(storage.connect(db)) as c, c:
                c.executescript(main.SCHEMA)
                c.execute("PRAGMA user_version=8")
                c.execute("INSERT INTO source_references(id,source_type,title,chapter_number) VALUES ('s1','canon','第233章人物卡',233)")
            with patch.multiple(main, DATA=data, DB=db, BACKUPS=data/"backups", DATA_MODE="custom"):
                with patch.object(main, "connect", lambda path=db: storage.connect(path)):
                    async with main.app.router.lifespan_context(main.app):
                        payload = {
                            "key":"strength","name":"力量","category":"base","data_type":"integer",
                            "unit":"点","default_policy":"no_default","display_group":"基础属性",
                            "display_order":10,"visibility_group":"basic","is_resource":False,
                            "has_current_max":False,"status":"active","description":"基础属性",
                            "original_labels":["力量"],"sources":[
                                {"source_id":"s1","evidence_level":"A","evidence_type":"explicit","confidence":1}
                            ]
                        }
                        code, created = await request("POST","/api/mechanics/attributes",payload)
                        self.assertEqual(code,201,created)
                        self.assertEqual(created["default_value"],None)
                        self.assertEqual(created["sources"][0]["evidence_level"],"A")
                        self.assertEqual(created["category"],"base")
                        attribute_id=created["id"]

                        updated={**payload,"name":"力量（修订）","description":"修订后的说明",
                                 "original_labels":["力量","力量值"]}
                        code, saved=await request("PUT",f"/api/mechanics/attributes/{attribute_id}",updated)
                        self.assertEqual(code,200,saved)
                        self.assertEqual(saved["name"],"力量（修订）")
                        self.assertEqual(saved["original_labels"],["力量","力量值"])

                        code, archived=await request("POST",f"/api/mechanics/attributes/{attribute_id}/archive")
                        self.assertEqual(code,200,archived)
                        self.assertEqual(archived["status"],"archived")
                        code, active=await request("GET","/api/mechanics/attributes",query=b"include_archived=false")
                        self.assertEqual(code,200)
                        self.assertEqual(active,[])

    async def test_default_policy_and_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            data=Path(directory); db=data/"hms.db"
            with closing(storage.connect(db)) as c, c:
                c.executescript(main.SCHEMA)
                c.execute("PRAGMA user_version=8")
            with patch.multiple(main,DATA=data,DB=db,BACKUPS=data/"backups",DATA_MODE="custom"):
                with patch.object(main,"connect",lambda path=db: storage.connect(path)):
                    async with main.app.router.lifespan_context(main.app):
                        bad={"key":"bad","name":"错误属性","default_policy":"no_default","default_value":"0"}
                        self.assertEqual((await request("POST","/api/mechanics/attributes",bad))[0],422)
                        bad={"key":"bad","name":"错误属性","default_policy":"configured_default"}
                        self.assertEqual((await request("POST","/api/mechanics/attributes",bad))[0],422)
                        good={"key":"zero_stat","name":"明确为零","default_policy":"explicit_zero","data_type":"integer"}
                        code,created=await request("POST","/api/mechanics/attributes",good)
                        self.assertEqual(code,201,created)
                        self.assertEqual(created["default_value"],"0")

    async def test_schema_v5_migration_preserves_existing_attribute_and_growth(self):
        with tempfile.TemporaryDirectory() as directory:
            data=Path(directory); db=data/"hms.db"
            with closing(storage.connect(db)) as c, c:
                c.executescript(main.SCHEMA)
                c.execute("INSERT INTO entities(id,entity_type,name) VALUES ('p','profession','测试职业')")
                c.execute("INSERT INTO professions(entity_id) VALUES ('p')")
                c.execute("INSERT INTO attribute_definitions(id,key,name) VALUES ('a','power','力量')")
                c.execute("INSERT INTO profession_stages VALUES ('p','root','起始',5)")
                c.execute("INSERT INTO profession_stage_growth VALUES ('p','root',1,'a',2.0,NULL)")
                for table in reversed(storage.V8_TABLES):
                    c.execute(f"DROP TABLE {table}")
                c.execute("DROP TABLE snapshot_attribute_values")
                c.execute("DROP TABLE character_snapshots")
                c.execute("DROP TABLE attribute_definition_sources")
                c.execute("DROP TABLE attribute_definition_metadata")
                c.execute("PRAGMA user_version=5")
            with patch.multiple(main,DATA=data,DB=db,BACKUPS=data/"backups",DATA_MODE="custom"):
                with patch.object(main,"connect",lambda path=db: storage.connect(path)):
                    async with main.app.router.lifespan_context(main.app):
                        with closing(storage.connect(db,readonly=True)) as c:
                            self.assertEqual(storage.version(c),8)
                            self.assertEqual(c.execute("SELECT name FROM attribute_definitions WHERE id='a'").fetchone()[0],"力量")
                            self.assertEqual(c.execute("SELECT amount FROM profession_stage_growth WHERE attribute_id='a'").fetchone()[0],2.0)
                            self.assertEqual(c.execute("SELECT status FROM attribute_definition_metadata WHERE attribute_id='a'").fetchone()[0],"active")
                            self.assertEqual(c.execute("PRAGMA foreign_key_check").fetchall(),[])

    async def test_json_exchange_v2_v3_v4_v5_compatibility(self):
        with tempfile.TemporaryDirectory() as directory:
            data=Path(directory); db=data/"hms.db"
            with closing(storage.connect(db)) as c, c:
                c.executescript(main.SCHEMA)
                c.execute("PRAGMA user_version=8")
                c.execute("INSERT INTO source_references(id,source_type,title) VALUES ('src','canon','测试来源')")
                c.execute("INSERT INTO attribute_definitions(id,key,name) VALUES ('a','strength','力量')")
                c.execute("INSERT INTO attribute_definition_metadata(attribute_id,default_policy) VALUES ('a','no_default')")
                c.execute("INSERT INTO attribute_definition_sources(attribute_id,source_id,evidence_level) VALUES ('a','src','A')")
            with patch.multiple(main,DATA=data,DB=db,BACKUPS=data/"backups",DATA_MODE="custom"):
                with patch.object(main,"connect",lambda path=db: storage.connect(path)):
                    async with main.app.router.lifespan_context(main.app):
                        code, exported=await request("GET","/api/export")
                        self.assertEqual((code,exported["version"]),(200,7))
                        version_tables={
                            2: set(main.TABLES)-set(storage.V4_TABLES)-set(storage.V5_TABLES)-set(storage.V6_TABLES),
                            3: set(main.TABLES)-set(storage.V5_TABLES)-set(storage.V6_TABLES),
                            4: set(main.TABLES)-set(storage.V6_TABLES),
                            5: set(main.TABLES),
                        }
                        for version,tables in version_tables.items():
                            legacy={"format":"hms-foundation","version":version,
                                    "tables":{k:v for k,v in exported["tables"].items() if k in tables and k not in storage.V7_TABLES + storage.V8_TABLES}}
                            code,result=await request("POST","/api/import",legacy,query=b"confirm=true")
                            self.assertEqual(code,200,(version,result))
                            with closing(storage.connect(db,readonly=True)) as c:
                                self.assertEqual(storage.version(c),8)
                                self.assertEqual(c.execute("SELECT COUNT(*) FROM attribute_definitions").fetchone()[0],1)
                                # Older formats legitimately omit the v6 evidence link.
                                expected=1 if version==5 else 0
                                self.assertEqual(c.execute("SELECT COUNT(*) FROM attribute_definition_sources").fetchone()[0],expected)

    async def test_archiving_attribute_does_not_remove_growth_reference(self):
        with tempfile.TemporaryDirectory() as directory:
            data=Path(directory); db=data/"hms.db"
            with closing(storage.connect(db)) as c, c:
                c.executescript(main.SCHEMA)
                c.execute("PRAGMA user_version=8")
                c.execute("INSERT INTO entities(id,entity_type,name) VALUES ('p','profession','测试职业')")
                c.execute("INSERT INTO professions(entity_id) VALUES ('p')")
                main.baseline(c,"p")
                c.execute("INSERT INTO attribute_definitions(id,key,name) VALUES ('a','strength','力量')")
                c.execute("INSERT INTO attribute_definition_metadata(attribute_id) VALUES ('a')")
                c.execute("INSERT INTO profession_stages VALUES ('p','root','起点',3)")
                c.execute("INSERT INTO profession_stage_growth VALUES ('p','root',1,'a',2,NULL)")
            with patch.multiple(main,DATA=data,DB=db,BACKUPS=data/"backups",DATA_MODE="custom"):
                with patch.object(main,"connect",lambda path=db: storage.connect(path)):
                    async with main.app.router.lifespan_context(main.app):
                        code,archived=await request("POST","/api/mechanics/attributes/a/archive")
                        self.assertEqual(code,200,archived)
                        with closing(storage.connect(db,readonly=True)) as c:
                            self.assertEqual(c.execute("SELECT COUNT(*) FROM profession_stage_growth WHERE attribute_id='a'").fetchone()[0],1)
                            self.assertEqual(c.execute("SELECT status FROM attribute_definition_metadata WHERE attribute_id='a'").fetchone()[0],"archived")

    async def test_attribute_key_cannot_change_after_growth_reference(self):
        with tempfile.TemporaryDirectory() as directory:
            data=Path(directory); db=data/"hms.db"
            with closing(storage.connect(db)) as c, c:
                c.executescript(main.SCHEMA)
                c.execute("PRAGMA user_version=8")
                c.execute("INSERT INTO entities(id,entity_type,name) VALUES ('p','profession','测试职业')")
                c.execute("INSERT INTO professions(entity_id) VALUES ('p')")
                main.baseline(c,"p")
                c.execute("INSERT INTO attribute_definitions(id,key,name) VALUES ('a','strength','力量')")
                c.execute("INSERT INTO attribute_definition_metadata(attribute_id) VALUES ('a')")
                c.execute("INSERT INTO profession_stages VALUES ('p','root','起点',3)")
                c.execute("INSERT INTO profession_stage_growth VALUES ('p','root',1,'a',2,NULL)")
            with patch.multiple(main,DATA=data,DB=db,BACKUPS=data/"backups",DATA_MODE="custom"):
                with patch.object(main,"connect",lambda path=db: storage.connect(path)):
                    async with main.app.router.lifespan_context(main.app):
                        current=(await request("GET","/api/mechanics/attributes"))[1][0]
                        changed={k:v for k,v in current.items() if k!="id"}
                        changed.update({"key":"power","sources":[]})
                        code,result=await request("PUT","/api/mechanics/attributes/a",changed)
                        self.assertEqual(code,409,result)
                        with closing(storage.connect(db,readonly=True)) as c:
                            self.assertEqual(c.execute("SELECT key FROM attribute_definitions WHERE id='a'").fetchone()[0],"strength")


if __name__=="__main__":
    unittest.main()
