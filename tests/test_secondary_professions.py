"""Secondary profession JSON/CSV compatibility and transaction checks."""
import csv
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import main
from backend.app.services import mechanics, storage


class SecondaryProfessionsTests(unittest.TestCase):
    def setUp(self):
        data = Path(self.enterContext(tempfile.TemporaryDirectory()))
        db = data/"hms.db"
        self.enterContext(patch.multiple(main, DATA=data, DB=db, BACKUPS=data/"backups", DATA_MODE="custom",
                                         connect=lambda: storage.connect(db)))
        self.client = self.enterContext(TestClient(main.app))
        self.assertEqual(Path(self.client.get("/api/health").json()["data_dir"]), data)

    def send(self, payload, commit=False, format="json", code=200):
        content = json.dumps(payload, ensure_ascii=False) if format == "json" else payload
        result = self.client.post("/api/secondary-professions/batch", json=dict(format=format,content=content,commit=commit))
        self.assertEqual(result.status_code, code, result.text)
        return result.json()

    def test_json_and_csv_use_same_profile_with_revision_and_v7_roundtrip(self):
        initial = dict(id="trade",name="测试工匠",profile=dict(max_level=10))
        self.assertEqual(self.send([initial])["counts"]["new"],1)
        detail = "/api/professions/trade/secondary"
        self.assertEqual(self.client.get(detail).status_code,404)
        self.assertTrue(self.send([initial],True)["committed"])
        content = io.StringIO(newline="")
        csv.writer(content).writerows([
            ["id","name","revision","max_level","stages","effects"],
            ["trade","测试工匠","1","12",'[{"name":"入门","max_level":5}]','包含逗号,和\n换行'],
        ])
        preview = self.send(content.getvalue(),format="csv")
        self.assertEqual(preview["counts"]["update"],1)
        self.assertEqual(self.client.get(detail).json()["profile"]["max_level"],10)
        self.assertTrue(self.send(content.getvalue(),True,"csv")["committed"])
        saved = self.client.get(detail).json()
        self.assertEqual(saved["profile"],preview["records"][0]["profile"])
        self.assertEqual(saved["revision"],2)
        self.assertEqual(self.send(content.getvalue(),True,"csv")["counts"]["duplicate"],1)
        export = self.client.get("/api/export").json()
        self.assertEqual(export["version"],7)
        restored = self.client.post("/api/import?confirm=true",json=export)
        self.assertEqual(restored.status_code,200,restored.text)
        self.assertEqual(self.client.get(detail).json(),saved)

    def test_stale_protected_and_invalid_records_reject_whole_batch(self):
        original = dict(id="trade",name="测试工匠",profile=dict(max_level=10))
        self.send([original],True)
        protected = self.client.post("/api/entities",json=dict(
            id="protected",name="原著档案",source_type="canon",entity_type="profession"))
        self.assertEqual(protected.status_code,200,protected.text)
        fresh = dict(id="fresh",name="新职业",profile={})
        stale = {**original,"profile":{"max_level":11}}
        incoming = [{**fresh,"id":"protected"},stale,fresh,dict(id="bad",name="错误",profile={"max_level":0})]
        result = self.send(incoming,True)
        self.assertEqual(result["counts"],dict(new=1,update=0,duplicate=0,conflict=2,invalid=1))
        self.assertFalse(result["committed"])
        self.assertEqual(self.client.get("/api/entities/fresh").status_code,404)
        self.assertEqual(self.client.get("/api/professions/trade/secondary").json()["profile"]["max_level"],10)

    def test_mid_batch_error_rolls_back_entities_and_profiles(self):
        replace = mechanics.replace

        def fail_second(conn, eid, plan, **kwargs):
            if eid == "second":
                raise storage.StorageError("模拟事务失败")
            return replace(conn, eid, plan, **kwargs)

        with patch.object(mechanics,"replace",side_effect=fail_second):
            self.send([dict(id=key,name=key,profile={}) for key in ("first","second")],True,code=400)
        for key in ("first","second"):
            self.assertEqual(self.client.get(f"/api/entities/{key}").status_code,404)

