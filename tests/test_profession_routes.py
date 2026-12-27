"""Round-trip and isolation coverage for the visual profession graph."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import main
from backend.app.services import storage


class ProfessionRoutesTests(unittest.TestCase):
    def setUp(self):
        temporary = Path(self.enterContext(tempfile.TemporaryDirectory()))
        db = temporary / "hms.db"
        self.enterContext(patch.multiple(main, DATA=temporary, DB=db, BACKUPS=temporary/"backups",
                                        DATA_MODE="custom", connect=lambda path=db: storage.connect(path)))
        self.client = self.enterContext(TestClient(main.app))
        self.assertEqual(Path(self.client.get("/api/health").json()["data_dir"]), temporary)
        for key, source in (("custom", "fanmade"), ("copy", "fanmade"), ("canon", "canon")):
            response = self.client.post("/api/entities", json={
                "id":key, "entity_type":"profession", "name":key, "source_type":source,
            })
            self.assertEqual(response.status_code, 200, response.text)
        self.url = "/api/professions/custom/route"
        self.graph = {
            "system":"测试职业体系",
            "directions":[{"id":key,"name":key} for key in ("a","b","c")],
            "markers":[{"id":"first","label":"一转","x":260},{"id":"second","label":"二转","x":500}],
            "nodes":[{"id":key,"name":key if cap else None,"max_level":cap,"x":x,"y":y,
                      "direction_id":direction,"marker_id":marker,"placeholder":cap is None}
                     for key,cap,x,y,direction,marker in (
                         ("root",10,20,100,None,None),("left",20,300,70,"a","first"),
                         ("right",30,300,180,"b","first"),("end",None,600,100,"c","second"))],
            "links":[{"id":f"edge_{index}","source":a,"target":b,"kind":kind}
                     for index,(a,b,kind) in enumerate((("root","left","branch"),("root","right","branch"),
                                                      ("left","end","merge"),("right","end","merge")))],
        }

    def test_graph_save_preview_copy_and_v7_round_trip(self):
        mechanics = "/api/professions/custom/mechanics"
        plan = {"stages":[{"stage_key":"legacy","name":"既有职阶","max_level":2}],"revision":0}
        response = self.client.put(mechanics,json=plan)
        self.assertEqual(response.status_code, 200, response.text)
        old = response.json()
        self.assertEqual(self.client.get(self.url).json()["graph"]["nodes"][0]["name"], "既有职阶")
        payload = {"revision":1,"graph":self.graph}
        self.assertEqual(self.client.post(self.url+"/preview",json=payload).status_code, 200)
        self.assertEqual(self.client.get(self.url).json()["revision"], 1)
        saved = self.client.put(self.url,json=payload)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(self.client.get(self.url).json(), saved.json())
        self.assertEqual(self.client.get(mechanics).json()["stages"],old["stages"])
        self.assertEqual(self.client.put(self.url,json=payload).status_code,409)
        self.assertIsNone(saved.json()["graph"]["nodes"][-1]["max_level"])
        copy = deepcopy(saved.json()["graph"])
        copy["system"] = "复制路线"
        self.assertEqual(self.client.put("/api/professions/copy/route",json={"revision":0,"graph":copy}).status_code,200)
        self.assertEqual(self.client.get(self.url).json()["graph"]["system"],"测试职业体系")
        backup = self.client.get("/api/export").json()
        self.assertEqual(backup["version"],7)
        response = self.client.post("/api/import?confirm=true",json=backup)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(self.client.get(self.url).json(),saved.json())

    def test_invalid_and_canon_writes_preserve_original(self):
        bad = deepcopy(self.graph)
        bad["links"].append({"id":"loop","source":"end","target":"root","kind":"progression"})
        self.assertEqual(self.client.put(self.url,json={"revision":0,"graph":bad}).status_code,422)
        bad = deepcopy(self.graph)
        bad["nodes"][0]["source_id"] = "missing_source"
        self.assertEqual(self.client.put(self.url,json={"revision":0,"graph":bad}).status_code,400)
        self.assertEqual(self.client.put("/api/professions/canon/route",json={"revision":0,"graph":self.graph}).status_code,409)
        self.assertEqual(self.client.get(self.url).json()["revision"],0)

    def test_restore_growth_keeps_current_route_extension(self):
        mechanics_url = "/api/professions/custom/mechanics"
        first = {"stages":[{"stage_key":"base","name":"基础","max_level":1}],"revision":0}
        self.assertEqual(self.client.put(mechanics_url,json=first).status_code,200)
        route = self.client.get(self.url).json(); route["graph"]["system"]="保留路线"
        self.assertEqual(self.client.put(self.url,json=route).status_code,200)
        current = self.client.get(mechanics_url).json()
        changed = {"stages":[{"stage_key":"later","name":"后续","max_level":2}],"revision":current["revision"]}
        self.assertEqual(self.client.put(mechanics_url,json=changed).status_code,200)
        current = self.client.get(mechanics_url).json()
        restored = self.client.post("/api/professions/custom/mechanics/restore",json={"revision":1,"expected_revision":current["revision"]})
        self.assertEqual(restored.status_code,200,restored.text)
        self.assertEqual(self.client.get(self.url).json()["graph"]["system"],"保留路线")
