"""API coverage for pinned careers, append-only events and declared calculation."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend.app import main
from backend.app.services import storage
from tests.test_mechanics import request


class CharacterGrowthTests(unittest.IsolatedAsyncioTestCase):
    async def test_character_progression(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            db = data / "hms.db"
            with patch.multiple(main, DATA=data, DB=db, BACKUPS=data/"backups",
                                DATA_MODE="custom", connect=lambda path=db: storage.connect(path)):
                async with main.app.router.lifespan_context(main.app):
                    await self.exercise()

    async def submit(self, method, path, body, expected=200):
        status, payload = await request(method, path, body)
        self.assertEqual(status, expected, payload)
        return payload

    async def exercise(self):
        await self.submit("POST", "/api/entities", {"id":"person","name":"测试人物","entity_type":"character"})
        await self.submit("POST", "/api/entities", {"id":"job","name":"测试职业","entity_type":"profession"})
        await self.submit("POST", "/api/entities", {"id":"skill","name":"测试技能","entity_type":"skill","detail":{"max_level":2}})
        await self.submit("POST", "/api/entities", {"id":"gear","name":"测试装备","entity_type":"equipment"})
        attr = await self.submit("POST", "/api/mechanics/attributes", {"key":"strength","name":"力量"}, 201)
        unknown = await self.submit("POST", "/api/mechanics/attributes", {"key":"luck","name":"幸运"}, 201)
        aid = attr["id"]
        plan = {
            "revision":0,
            "stages":[{"stage_key":key,"name":key,"max_level":cap,"growth":[
                {"level":level,"attribute_id":aid,"amount":3}
                for level in range(1,cap+1)
            ]} for key,cap in (("root",2),("left",2),("right",1))],
            "transitions":[
                {"from_stage":"root","to_stage":"left","required_level":2,"choice_group":"route"},
                {"from_stage":"root","to_stage":"right","required_level":2,"choice_group":"route"},
                {"from_stage":"left","to_stage":"right","required_level":1,"choice_group":"route"},
            ],
        }
        plan_url = "/api/professions/job/mechanics"
        await self.submit("PUT", plan_url, plan)
        path = "/api/characters/person/growth"
        _, state = await request("GET", path)

        async def event(kind, expected=201, **fields):
            nonlocal state
            result = await self.submit("POST", path, {
                "kind":kind,"chapter":233,"expected_growth_revision":state["revision"],
                "expected_epoch":state["epoch"],**fields,
            }, expected)
            if expected == 201:
                state=result
            return result

        acquire={"definition_id":"job","role":"main","stage_key":"root"}
        await event("profession_acquired", **acquire)
        job=state["professions"][0]["id"]
        await event("profession_acquired", 400, **acquire)
        await event("profession_acquired", **{**acquire,"role":"secondary"})
        await event("profession_branch_selection", 400, instance_id=job, stage_key="left")
        await event("profession_level_up", instance_id=job)
        await event("profession_level_up", 400, instance_id=job)
        await event("profession_branch_selection", instance_id=job, stage_key="left")
        await event("profession_branch_selection", 400, instance_id=job, stage_key="right")
        await event("profession_level_up", 409, instance_id=job, expected_growth_revision=0)
        await event("skill_acquired", definition_id="skill", skill_kind="perk", level=1, effect_ref="perk-v1")
        skill=state["skills"][0]["id"]
        await event("skill_level_up", instance_id=skill)
        await event("skill_level_up", 400, instance_id=skill)
        await event("equipment_acquired", definition_id="gear", level=1)
        gear=state["equipment"][0]["id"]
        await event("equipment_removed", instance_id=gear)
        await event("race_evolution", before={"race":"人类"}, after={"race":"测试种族"})
        await self.submit("PUT", plan_url, {"revision":1,"stages":[],"transitions":[]})
        status, pinned = await request("GET", plan_url+"/history/1")
        self.assertEqual(status, 200, pinned)
        self.assertEqual(len(pinned["stages"]),3)
        result=await self.submit("POST","/api/characters/person/calculate",{
            "base":[{"attribute_id":aid,"status":"known","value":10},
                    {"attribute_id":unknown["id"],"status":"unknown"}],
            "effects":[{"phase":"perk","operation":"multiply","amount":2,"attribute_id":aid,
                        "instance_id":skill,"rule_version":"test-1","evidence_level":"测试","description":"测试专长"}],
        })
        calculated={x["attribute_id"]:x for x in result["attributes"]}
        self.assertEqual(calculated[aid]["value"],44)
        self.assertIsNone(calculated[unknown["id"]]["value"])
        self.assertEqual(result["trace"][-1]["delta"],22)
        self.assertEqual(state["professions"][0]["cumulative_level"],3)
        self.assertEqual(state["events"][0]["after"]["race"],"测试种族")

        _, export = await request("GET","/api/export")
        await self.submit("POST","/api/backups",None)
        _, backups=await request("GET","/api/backups")
        manual=next(b["name"] for b in backups if "manual" in b["name"])
        status, restored=await request("POST","/api/backups/restore/"+manual)
        self.assertEqual(status,200,restored)
        status, restored_state=await request("GET",path)
        self.assertEqual(restored_state["events"],state["events"])
        self.assertNotEqual(restored_state["epoch"],state["epoch"])
        status, imported=await request("POST","/api/import",export,b"confirm=true")
        self.assertEqual(status,200,imported)
