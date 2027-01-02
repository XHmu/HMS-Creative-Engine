"""Targeted tests for HMS-DATA-ENGINE-005-R1 fixes (defects A-F).

Uses throwaway Schema 9 copies of the pilot fixture (never the formal DB) to
verify:
A. business table fields are written after the baseline placeholder;
B. latest candidate revisions / dispositions drive the business projection
   (modify / reject / re-map / restart);
C. identical repeat mapping never duplicates rows (entity_aliases etc.) and
   same-name objects of different categories stay independent (高燃弹药);
D. both character snapshot structures map safely with value provenance;
E. source_type is separated from review state (canon candidate != fanmade);
F. repeatable temporary business preparation marks version/revision and
   never overwrites existing data or user edits.
"""
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from backend.app import main
from backend.app.services import candidate_character_mapping as ccm
from backend.app.services import storage, temp_business as tb
from tools.migrate_schema9_temp import copy_and_migrate
from tools.prepare_temp_business import prepare as prepare_business

FIXTURE = Path(__file__).resolve().parents[1].parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"
PKG = "f" * 64
ROW_SHA = "a" * 64
EVID_SHA = "b" * 64
NOW = "2027-01-03T00:00:00+00:00"


def _asset(c, aid, local_id, kind, payload, *, chapters=None, source_refs=None,
           reference_candidates=None, orig_payload=None, row_sha=ROW_SHA):
    chapters = chapters or []
    source_refs = source_refs or []
    reference_candidates = reference_candidates or []
    original = {
        "asset_id": aid, "local_id": local_id, "kind": kind, "unit": "unit-1",
        "chapters": chapters, "source_refs": source_refs,
        "reference_candidates": reference_candidates,
        "locator": {"source_row_sha256": row_sha},
        "payload": orig_payload if orig_payload is not None else payload,
    }
    c.execute(
        "INSERT INTO staging_assets(asset_id,package_sha256,unit,kind,local_id,chapters_json,"
        "source_refs_json,reference_candidates_json,locator_json,original_payload_json,row_sha256) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (aid, PKG, "unit-1", kind, local_id, json.dumps(chapters, ensure_ascii=False),
         json.dumps(source_refs, ensure_ascii=False),
         json.dumps(reference_candidates, ensure_ascii=False),
         json.dumps({"source_row_sha256": row_sha}, ensure_ascii=False),
         json.dumps(original, ensure_ascii=False), row_sha),
    )
    c.execute("INSERT INTO staging_asset_revisions(asset_id,revision,candidate_json,disposition,reason,"
              "edited_by,edited_at) VALUES(?,?,?,?,?,?,?)",
              (aid, 1, json.dumps(original, ensure_ascii=False), "unreviewed", None, "test", "t1"))


def _revise(c, aid, revision, candidate_payload, disposition, reason=None):
    c.execute("INSERT INTO staging_asset_revisions(asset_id,revision,candidate_json,disposition,"
              "reason,edited_by,edited_at) VALUES(?,?,?,?,?,?,?)",
              (aid, revision, json.dumps(candidate_payload, ensure_ascii=False),
               disposition, reason or "test-revised", "test", NOW))


class R1Fixture(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.db = self.dir / "hms.db"
        copy_and_migrate(FIXTURE, self.db)
        self.c = storage.connect(self.db)
        self.c.row_factory = sqlite3.Row
        self.c.execute("INSERT OR IGNORE INTO staging_packages(sha256,package_name,asset_schema,"
                       "source_book_sha256,row_count,imported_at) VALUES(?,?,?,?,?,?)",
                       (PKG, "fixture", "test", None, 0, NOW))
        _asset(self.c, "ev-1", "EV-001", "source_evidence",
               {"evidence_id": "EV-001", "chapter_number": 12,
                "source_title": "第12章", "evidence_text": "证据"}, row_sha=EVID_SHA)
        self.c.commit()

    def tearDown(self):
        self.c.close()
        self._tmp.cleanup()

    def _commit(self):
        self.c.commit()

    def _check(self):
        self.assertEqual(self.c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(self.c.execute("PRAGMA foreign_key_check").fetchall(), [])
        main.check(self.c)

    def _entity(self, name):
        return self.c.execute(
            "SELECT * FROM entities WHERE name=? AND id LIKE 'cand_%'", (name,)).fetchone()

    def _snapshot_count(self):
        return self.c.execute("SELECT count(*) FROM character_snapshots WHERE id LIKE 'cand_snap_%'").fetchone()[0]


class TaskABusinessFieldsAndSourceTests(R1Fixture):
    def setUp(self):
        super().setUp()
        cases = [
            ("d-skill", "L-SKILL", "ability_candidate", {"entity_kind": "skill", "name": "技能甲"}),
            ("d-perk", "L-PERK", "entity_candidate", {"entity_kind": "specialty", "canonical_name": "专长甲"}),
            ("d-talent", "L-TALENT", "entity_candidate", {"entity_kind": "talent", "canonical_name": "天赋甲"}),
            ("d-know", "L-KNOW", "ability_candidate",
             {"entity_kind": "profession_knowledge", "name": "知识甲"}),
            ("d-power", "L-POWER", "ability_candidate", {"entity_kind": "ability", "name": "能力甲"}),
            ("d-equip", "L-EQUIP", "item_candidate",
             {"entity_kind": "equipment", "canonical_name": "装备甲", "quality_values": ["灰"]}),
            ("d-equip2", "L-EQUIP2", "item_candidate",
             {"entity_kind": "equipment", "canonical_name": "装备乙", "quality": "未明确"}),
            ("d-prof", "L-PROF", "profession_candidate",
             {"profession_name": "机械入门者", "system_type": "机械系"}),
            ("d-char", "L-CHAR", "entity_candidate",
             {"entity_kind": "character", "canonical_name": "人物甲", "audit_status": "pending_review"}),
            ("d-fan", "L-FAN", "entity_candidate",
             {"entity_kind": "character", "canonical_name": "同人甲", "source_type": "FAN_WORK"}),
            ("d-derived", "L-DERIVED", "entity_candidate",
             {"entity_kind": "character", "canonical_name": "派生甲", "source_type": "CANON_DERIVED"}),
        ]
        for aid, lid, kind, payload in cases:
            _asset(self.c, aid, lid, kind, payload, chapters=[12], source_refs=["EV-001"],
                   reference_candidates=[{"source_id": "EV-001", "status": "local_unique"}])
        self._commit()

    def test_business_fields_written_and_sources_separated(self):
        s1 = tb.materialize(self.c)
        self.c.commit()
        s2 = tb.materialize(self.c)
        self.c.commit()
        self.assertEqual({k: v for k, v in s1.items() if k != "materialized_at"},
                         {k: v for k, v in s2.items() if k != "materialized_at"})
        ent = {r["name"]: r for r in self.c.execute("SELECT * FROM entities WHERE id LIKE 'cand_asset_%'")}
        # Task A: dedicated table business fields are written after placeholder.
        skills = {r["entity_id"]: r["skill_category"] for r in self.c.execute("SELECT * FROM skills")}
        kinds = {r["entity_id"]: r["ability_kind"] for r in self.c.execute("SELECT * FROM ability_definition_context")}
        self.assertEqual(skills[ent["技能甲"]["id"]], "skill")
        self.assertEqual(kinds[ent["技能甲"]["id"]], "skill")
        self.assertEqual(kinds[ent["专长甲"]["id"]], "perk")
        self.assertEqual(kinds[ent["天赋甲"]["id"]], "talent")
        self.assertEqual(kinds[ent["知识甲"]["id"]], "knowledge")
        self.assertEqual(kinds[ent["能力甲"]["id"]], "power")
        equipment = {r["entity_id"]: r for r in self.c.execute("SELECT * FROM equipment")}
        self.assertEqual(equipment[ent["装备甲"]["id"]]["quality"], "灰")
        self.assertIsNone(equipment[ent["装备乙"]["id"]]["quality"])
        prof = self.c.execute("SELECT profession_category FROM professions WHERE entity_id=?",
                              (ent["机械入门者"]["id"],)).fetchone()[0]
        self.assertEqual(prof, "机械系")
        extra = json.loads(self.c.execute("SELECT extra_data FROM character_profiles WHERE entity_id=?",
                                          (ent["人物甲"]["id"],)).fetchone()[0])
        self.assertEqual(extra["candidate_source_asset_id"], "d-char")
        self.assertEqual(extra["business_category"], "character")
        # Task E: source provenance separated from review state.
        self.assertEqual((ent["人物甲"]["source_type"], ent["人物甲"]["canon_status"]), ("canon", "proposed"))
        self.assertEqual((ent["同人甲"]["source_type"], ent["同人甲"]["canon_status"]), ("fanmade", "proposed"))
        self.assertEqual((ent["派生甲"]["source_type"], ent["派生甲"]["canon_status"]), ("derived", "inferred"))
        self.assertEqual(self.c.execute("SELECT source_type FROM entities WHERE id=?",
                                        (ent["人物甲"]["id"],)).fetchone()[0], "canon")
        self.assertEqual(self.c.execute("SELECT count(*) FROM entity_aliases").fetchone()[0],
                         self.c.execute("SELECT count(*) FROM (SELECT DISTINCT entity_id,alias FROM entity_aliases)").fetchone()[0])
        # User-edited entity is preserved across re-materialization.
        self.c.execute("UPDATE entities SET name='用户自改人名', metadata=json_set(metadata,'$.user_edited',1) WHERE id=?",
                       (ent["人物甲"]["id"],))
        self.c.commit()
        tb.materialize(self.c)
        self.c.commit()
        self.assertEqual(self.c.execute("SELECT name FROM entities WHERE id=?",
                                        (ent["人物甲"]["id"],)).fetchone()[0], "用户自改人名")
        self._check()


class TaskBRevisionSyncTests(R1Fixture):
    def setUp(self):
        super().setUp()
        _asset(self.c, "d-char", "L-CHAR", "entity_candidate",
               {"entity_kind": "character", "canonical_name": "测试人物"})
        _asset(self.c, "d-eq1", "L-EQ1", "item_candidate",
               {"entity_kind": "equipment", "canonical_name": "装备甲"})
        _asset(self.c, "d-eq2", "L-EQ2", "item_candidate",
               {"entity_kind": "equipment", "canonical_name": "装备乙"})
        snap_payload = {
            "snapshot_id": "SNAP-T1", "character_name": "测试人物", "chapter": 1,
            "completeness": "full", "level": {"total_level": 2},
            "attributes": {"力量": 10, "神秘": None},
            "resources": {"hp_current": 20, "hp_max": 30, "qi": 1},
            "source_type": "CANON_EXPLICIT", "confidence": "high", "evidence": "第1章",
        }
        self.snap_payload = snap_payload
        _asset(self.c, "s-snap", "SNAP-T1", "character_snapshot", snap_payload, chapters=[1])
        _asset(self.c, "g-ev", "GE-T1", "growth_event",
               {"event_id": "GE-T1", "subject": "测试人物", "chapter_number": 1,
                "event_category": "level", "event_type": "level_up", "description": "升级至2级"})
        _asset(self.c, "a-acq", "ACQ-T1", "acquisition_candidate",
               {"subject": "测试人物", "chapter_number": 2, "event_type": "equipment_gain",
                "target": "装备甲", "evidence_ids": ["EV-001"]})
        _asset(self.c, "i-inst", "ITINST-T1", "item_instance_candidate",
               {"holder": "测试人物", "item_name": "装备甲", "state": "已装备",
                "chapter_number": 2})
        self._commit()

    def test_modify_reject_remap_and_restart(self):
        tb.materialize(self.c)
        stats = ccm.run_mapping(self.c)
        self.c.commit()
        self.assertEqual(stats["snapshots_written"], 1)
        snap = self.c.execute("SELECT * FROM character_snapshots WHERE id='cand_snap_s-snap'").fetchone()
        self.assertEqual((snap["chapter"], snap["total_level"]), (1, 2))
        ctx = json.loads(self.c.execute(
            "SELECT state_json FROM character_snapshot_context WHERE snapshot_id='cand_snap_s-snap'").fetchone()[0])
        self.assertEqual(ctx["source_type"], "canon")
        self.assertEqual(ctx["structure"], "character_name")
        attrs = {r["attribute_id"]: r for r in self.c.execute(
            "SELECT * FROM snapshot_attribute_values WHERE snapshot_id='cand_snap_s-snap'")}
        self.assertEqual(attrs["attr_cand_力量"]["status"], "known")
        self.assertEqual(attrs["attr_cand_力量"]["value"], 10)
        self.assertEqual(attrs["attr_cand_神秘"]["status"], "not_provided")
        self.assertEqual(self.c.execute("SELECT review_status FROM narrative_events WHERE id='cand_ev_g-ev'").fetchone()[0], "unreviewed")
        self.assertEqual(self.c.execute("SELECT count(*) FROM acquisition_events").fetchone()[0], 1)
        self.assertEqual(self.c.execute("SELECT count(*) FROM narrative_possessions").fetchone()[0], 1)
        # Modify revision 2 (accepted) for each candidate kind.
        _revise(self.c, "s-snap", 2, {**self.snap_payload, "chapter": 5, "completeness": "partial",
                                      "attributes": {"力量": 12}}, "accepted", "修改快照")
        _revise(self.c, "g-ev", 2, {"event_id": "GE-T1", "subject": "测试人物", "chapter_number": 5,
                                    "event_category": "level", "event_type": "level_up",
                                    "description": "升级至5级（修订）"}, "accepted", "修改事件")
        _revise(self.c, "a-acq", 2, {"subject": "测试人物", "chapter_number": 5,
                                     "event_type": "equipment_gain", "target": "装备乙",
                                     "evidence_ids": ["EV-001"]}, "accepted", "修改获取")
        _revise(self.c, "i-inst", 2, {"holder": "测试人物", "item_name": "装备乙",
                                      "state": "已装备", "chapter_number": 5}, "accepted", "修改实例")
        self.c.commit()
        tb.materialize(self.c)
        ccm.run_mapping(self.c)
        self.c.commit()
        snap = self.c.execute("SELECT * FROM character_snapshots WHERE id='cand_snap_s-snap'").fetchone()
        self.assertEqual((snap["chapter"], snap["total_level"]), (5, 2))
        ctx = json.loads(self.c.execute(
            "SELECT state_json FROM character_snapshot_context WHERE snapshot_id='cand_snap_s-snap'").fetchone()[0])
        self.assertEqual((ctx["source_revision"], ctx["source_disposition"]), (2, "accepted"))
        attrs = {r["attribute_id"]: r for r in self.c.execute(
            "SELECT * FROM snapshot_attribute_values WHERE snapshot_id='cand_snap_s-snap'")}
        self.assertEqual(attrs["attr_cand_力量"]["value"], 12)
        self.assertEqual(self.c.execute("SELECT description FROM narrative_events WHERE id='cand_ev_g-ev'").fetchone()[0], "升级至5级（修订）")
        self.assertEqual(self.c.execute("SELECT review_status FROM narrative_events WHERE id='cand_ev_g-ev'").fetchone()[0], "verified")
        self.assertEqual(self.c.execute("SELECT definition_id FROM narrative_possessions WHERE id='cand_pos_i-inst'").fetchone()[0],
                         "cand_asset_d-eq2")
        self.assertEqual(self.c.execute("SELECT definition_id FROM acquisition_events WHERE id='cand_acq_a-acq'").fetchone()[0],
                         "cand_asset_d-eq2")
        # Revision 3 rejected -> projection deactivated/removed, revisions preserved.
        _revise(self.c, "s-snap", 3, {**self.snap_payload, "chapter": 6}, "rejected", "拒绝快照")
        _revise(self.c, "g-ev", 3, {"event_id": "GE-T1", "subject": "测试人物", "chapter_number": 6,
                                    "event_category": "level", "event_type": "level_up",
                                    "description": "拒绝事件"}, "rejected", "拒绝事件")
        _revise(self.c, "a-acq", 3, {"subject": "测试人物", "chapter_number": 6,
                                     "event_type": "equipment_gain", "target": "装备乙"}, "rejected", "拒绝获取")
        _revise(self.c, "i-inst", 3, {"holder": "测试人物", "item_name": "装备乙"}, "rejected", "拒绝实例")
        _revise(self.c, "d-char", 2, {"entity_kind": "character", "canonical_name": "测试人物·修订"}, "accepted", "改名")
        _revise(self.c, "d-char", 3, {"entity_kind": "character", "canonical_name": "测试人物·拒绝"}, "rejected", "拒绝定义")
        self.c.commit()
        tb.materialize(self.c)
        ccm.run_mapping(self.c)
        self.c.commit()
        self.assertEqual(self.c.execute("SELECT count(*) FROM character_snapshots WHERE id='cand_snap_s-snap'").fetchone()[0], 0)
        self.assertEqual(self.c.execute("SELECT review_status FROM narrative_events WHERE id='cand_ev_g-ev'").fetchone()[0], "rejected")
        self.assertEqual(self.c.execute("SELECT count(*) FROM acquisition_events").fetchone()[0], 0)
        self.assertEqual(self.c.execute("SELECT count(*) FROM narrative_possessions").fetchone()[0], 0)
        ent = self.c.execute("SELECT * FROM entities WHERE id='cand_asset_d-char'").fetchone()
        self.assertEqual((ent["status"], json.loads(ent["metadata"])["candidate_status"]), ("archived", "rejected"))
        self.assertEqual(ent["name"], "测试人物·拒绝")
        self.assertEqual(json.loads(ent["metadata"])["source_revision"], 3)
        self.assertEqual(self.c.execute("SELECT count(*) FROM staging_asset_revisions WHERE asset_id='s-snap'").fetchone()[0], 3)
        self.assertEqual(self.c.execute("SELECT count(*) FROM staging_asset_revisions WHERE asset_id='d-char'").fetchone()[0], 3)
        original = json.loads(self.c.execute("SELECT original_payload_json FROM staging_assets WHERE asset_id='s-snap'").fetchone()[0])
        self.assertEqual(original["payload"]["chapter"], 1)
        # Restart reading: fresh connection validates and rejected data not panel-visible.
        self.c.close()
        self.c = storage.connect(self.db)
        self.c.row_factory = sqlite3.Row
        self._check()
        self.assertIsNotNone(self.c.execute("SELECT 1 FROM entities WHERE id='cand_asset_d-char'").fetchone())
        blocked = main.candidate_entity_blocked(self.c, "cand_asset_d-char")
        self.assertTrue(blocked)


class TaskCDuplicateAndSameNameTests(R1Fixture):
    def setUp(self):
        super().setUp()
        _asset(self.c, "d-char", "L-CHAR", "entity_candidate",
               {"entity_kind": "character", "canonical_name": "人物甲", "aliases": ["甲", "甲哥"]})
        _asset(self.c, "d-blue", "L-BLUE", "ability_candidate",
               {"entity_kind": "blueprint", "canonical_name": "高燃弹药"})
        _asset(self.c, "d-eq", "L-EQ", "item_candidate",
               {"entity_kind": "equipment", "canonical_name": "高燃弹药", "quality_values": ["灰"]})
        _asset(self.c, "d-dup-a", "L-DUPA", "item_candidate",
               {"entity_kind": "equipment", "canonical_name": "双装备"})
        _asset(self.c, "d-dup-b", "L-DUPB", "item_candidate",
               {"entity_kind": "equipment", "canonical_name": "双装备"})
        _asset(self.c, "i-blue", "ITINST-B", "item_instance_candidate",
               {"holder": "人物甲", "item_name": "高燃弹药", "state": "已装备"})
        _asset(self.c, "i-dup", "ITINST-D", "item_instance_candidate",
               {"holder": "人物甲", "item_name": "双装备", "state": "已装备"})
        _asset(self.c, "i-explicit", "ITINST-X", "item_instance_candidate",
               {"holder": "人物甲", "item_name": "双装备", "definition_id": "L-DUPB",
                "state": "已装备"})
        self._commit()

    def test_same_name_and_repeat_idempotency(self):
        tb.materialize(self.c)
        self.c.commit()
        s1 = ccm.run_mapping(self.c)
        self.c.commit()
        counts1 = s1["db_counts"]
        # Blueprint and equipment stay independent; item instance resolves equipment only.
        self.assertIsNotNone(self.c.execute("SELECT 1 FROM entities WHERE id='cand_asset_d-eq'").fetchone())
        self.assertIsNone(self.c.execute("SELECT 1 FROM entities WHERE id='cand_asset_d-blue'").fetchone())
        view = [d for d in tb.load_definitions(self.c)[0] if d["name"] == "高燃弹药"]
        self.assertEqual(sorted(d["business_category"] for d in view), ["blueprint", "equipment"])
        self.assertEqual(self.c.execute("SELECT definition_id FROM narrative_possessions WHERE id='cand_pos_i-blue'").fetchone()[0],
                         "cand_asset_d-eq")
        # Ambiguous same-name target without explicit id stays pending; explicit id resolves exactly.
        self.assertIsNone(self.c.execute("SELECT 1 FROM narrative_possessions WHERE id='cand_pos_i-dup'").fetchone())
        self.assertEqual(self.c.execute("SELECT definition_id FROM narrative_possessions WHERE id='cand_pos_i-explicit'").fetchone()[0],
                         "cand_asset_d-dup-b")
        reasons = s1["instance_unresolved_reasons"]
        self.assertTrue(any(k.startswith("ambiguous_definition_name:equipment") for k in reasons), reasons)
        # Repeat twice: no new rows anywhere (including entity_aliases).
        s2 = ccm.run_mapping(self.c)
        self.c.commit()
        s3 = ccm.run_mapping(self.c)
        self.c.commit()
        self.assertEqual(s2["db_counts"], counts1)
        self.assertEqual(s3["db_counts"], counts1)
        self.assertEqual(s3["snapshots_written"], 0)
        self.assertEqual(s3["instance_possessions_resolved"], 0)
        self.assertEqual(self.c.execute("SELECT count(*) FROM entity_aliases").fetchone()[0],
                         self.c.execute("SELECT count(*) FROM (SELECT DISTINCT entity_id,alias FROM entity_aliases)").fetchone()[0])
        # Pre-existing duplicate alias rows are cleaned by normalize/materialize.
        eid = "cand_asset_d-char"
        self.c.execute("INSERT INTO entity_aliases(entity_id,alias) VALUES(?,?)", (eid, "甲"))
        self.c.execute("INSERT INTO entity_aliases(entity_id,alias) VALUES(?,?)", (eid, "甲"))
        self.c.commit()
        tb.materialize(self.c)
        self.c.commit()
        self.assertEqual(self.c.execute(
            "SELECT count(*) FROM entity_aliases WHERE entity_id=? AND alias='甲'", (eid,)).fetchone()[0], 1)
        self._check()


class TaskDSnapshotStructuresTests(R1Fixture):
    def setUp(self):
        super().setUp()
        _asset(self.c, "d-ca", "L-CA", "entity_candidate",
               {"entity_kind": "character", "canonical_name": "人物甲"})
        _asset(self.c, "d-cb1", "L-CB1", "entity_candidate",
               {"entity_kind": "character", "canonical_name": "人物乙"})
        _asset(self.c, "d-cb2", "L-CB2", "entity_candidate",
               {"entity_kind": "character", "canonical_name": "人物乙"})
        _asset(self.c, "sn-old", "SNAP-OLD", "character_snapshot", {
            "snapshot_id": "SNAP-OLD", "character_name": "人物甲", "chapter": 3,
            "completeness": "full", "level": {"total_level": 5},
            "attributes": {"力量": 8}, "resources": {"hp_current": 10, "hp_max": 20, "qi": 2, "rank": "D"},
            "source_type": "CANON_EXPLICIT", "confidence": "high", "evidence": "第3章面板",
        }, chapters=[3])
        _asset(self.c, "sn-new", "SNAP-NEW", "character_snapshot", {
            "snapshot_id": "SNAP-NEW", "subject": "人物甲", "chapter_number": 7,
            "chapter_title": "标题", "completeness": "partial",
            "panel": {"level": 9, "attributes": {"力量": 11, "智力": None, "敏捷": "约12"},
                      "hp": "30/40", "energy": 5, "attributes_gained": {"力量": 2},
                      "specialties": ["专长"], "equipment": ["装备"], "statuses": ["流血"],
                      "note": "部分面板"},
            "notes": "部分面板说明", "evidence_ids": ["EV-001"], "audit_status": "pending_review",
        }, chapters=[7])
        _asset(self.c, "sn-amb", "SNAP-AMB", "character_snapshot", {
            "snapshot_id": "SNAP-AMB", "subject": "人物乙", "chapter_number": 8,
            "completeness": "partial", "panel": {"level": 1},
        }, chapters=[8])
        _asset(self.c, "sn-nodef", "SNAP-NODEF", "character_snapshot", {
            "snapshot_id": "SNAP-NODEF", "subject": "人物丙", "chapter_number": 9,
            "completeness": "partial", "panel": {"level": 2},
        }, chapters=[9])
        _asset(self.c, "sn-nochap", "SNAP-NOCHAP", "character_snapshot", {
            "snapshot_id": "SNAP-NOCHAP", "subject": "人物甲", "completeness": "partial",
            "panel": {"level": 3},
        })
        _asset(self.c, "sn-inf", "SNAP-INF", "character_snapshot", {
            "snapshot_id": "SNAP-INF", "subject": "人物甲", "chapter_number": 10,
            "completeness": "partial", "panel": {"level": 6, "attributes": {"力量": 20}},
            "audit_status": "inferred",
        }, chapters=[10])
        self._commit()

    def test_two_structures_and_provenance(self):
        tb.materialize(self.c)
        self.c.commit()
        stats = ccm.run_mapping(self.c)
        self.c.commit()
        self.assertEqual(stats["snapshots_by_structure"], {"character_name": 1, "subject_panel": 4})
        self.assertEqual(stats["snapshot_skipped_no_chapter"], 1)
        self.assertEqual(stats["snapshot_skipped_no_character"], 0)
        self.assertEqual(self._snapshot_count(), 5)
        old = self.c.execute("SELECT * FROM character_snapshots WHERE id='cand_snap_sn-old'").fetchone()
        self.assertEqual((old["chapter"], old["total_level"], old["power_rank"]), (3, 5, "D"))
        old_attrs = {r["attribute_id"]: r for r in self.c.execute(
            "SELECT * FROM snapshot_attribute_values WHERE snapshot_id='cand_snap_sn-old'")}
        self.assertEqual(old_attrs["attr_cand_力量"]["value"], 8)
        self.assertEqual(old_attrs["attr_cand_hp"]["current_value"], 10)
        self.assertEqual(old_attrs["attr_cand_hp"]["maximum_value"], 20)
        self.assertEqual(old_attrs["attr_cand_qi"]["current_value"], 2)
        new = self.c.execute("SELECT * FROM character_snapshots WHERE id='cand_snap_sn-new'").fetchone()
        self.assertEqual((new["chapter"], new["total_level"], new["character_id"]),
                         (7, 9, "cand_asset_d-ca"))
        new_attrs = {r["attribute_id"]: r for r in self.c.execute(
            "SELECT * FROM snapshot_attribute_values WHERE snapshot_id='cand_snap_sn-new'")}
        self.assertEqual((new_attrs["attr_cand_力量"]["status"], new_attrs["attr_cand_力量"]["value"]), ("known", 11))
        self.assertEqual(new_attrs["attr_cand_智力"]["status"], "not_provided")
        self.assertEqual(new_attrs["attr_cand_敏捷"]["status"], "unknown")
        self.assertIn("近似", new_attrs["attr_cand_敏捷"]["derivation"])
        self.assertEqual((new_attrs["attr_cand_hp"]["current_value"], new_attrs["attr_cand_hp"]["maximum_value"]), (30, 40))
        self.assertEqual(new_attrs["attr_cand_qi"]["current_value"], 5)
        self.assertNotIn("attr_cand_attributes_gained", new_attrs)
        ctx = json.loads(self.c.execute(
            "SELECT state_json FROM character_snapshot_context WHERE snapshot_id='cand_snap_sn-new'").fetchone()[0])
        self.assertEqual(ctx["structure"], "subject_panel")
        self.assertEqual(ctx["completeness"], "partial")
        self.assertIn("attributes_gained", ctx["unmapped_fields"])
        self.assertEqual(ctx["delta_values"]["attributes_gained"], {"力量": 2})
        self.assertEqual(ctx["raw_payload"]["snapshot_id"], "SNAP-NEW")
        nsc = self.c.execute(
            "SELECT completeness, snapshot_origin FROM narrative_snapshot_context WHERE snapshot_id='cand_snap_sn-new'").fetchone()
        self.assertEqual((nsc["completeness"], nsc["snapshot_origin"]), ("partial", "canon_observed"))
        # Ambiguous same-name subject resolves to a pending snapshot-subject entity, not first definition.
        amb = self.c.execute("SELECT * FROM character_snapshots WHERE id='cand_snap_sn-amb'").fetchone()
        amb_eid = amb["character_id"]
        self.assertNotIn(amb_eid, ("cand_asset_d-cb1", "cand_asset_d-cb2"))
        amb_meta = json.loads(self.c.execute("SELECT metadata FROM entities WHERE id=?", (amb_eid,)).fetchone()[0])
        self.assertEqual(amb_meta["resolution_source"], "pending_ambiguous_definition_name")
        self.assertEqual(sorted(amb_meta["ambiguous_definition_candidates"]), ["d-cb1", "d-cb2"])
        nodef = self.c.execute("SELECT character_id FROM character_snapshots WHERE id='cand_snap_sn-nodef'").fetchone()[0]
        nodef_meta = json.loads(self.c.execute("SELECT metadata FROM entities WHERE id=?", (nodef,)).fetchone()[0])
        self.assertEqual(nodef_meta["resolution_source"], "snapshot_subject_no_definition")
        # Inferred snapshot attribute uses derived status with explanation.
        inf_attrs = {r["attribute_id"]: r for r in self.c.execute(
            "SELECT * FROM snapshot_attribute_values WHERE snapshot_id='cand_snap_sn-inf'")}
        self.assertEqual(inf_attrs["attr_cand_力量"]["status"], "derived")
        self.assertTrue(inf_attrs["attr_cand_力量"]["derivation"])
        self.assertGreater(stats["snapshot_approx_values_retained"], 0)
        self.assertGreater(stats["snapshot_delta_fields_retained"], 0)
        self.assertGreater(stats["snapshot_identity_pending"], 0)
        self._check()


class TaskFPrepareToolTests(R1Fixture):
    def setUp(self):
        super().setUp()
        _asset(self.c, "d-char", "L-CHAR", "entity_candidate",
               {"entity_kind": "character", "canonical_name": "工具人物"})
        _asset(self.c, "d-skill", "L-SKILL", "ability_candidate",
               {"entity_kind": "skill", "name": "工具技能"})
        self._commit()

    def test_prepare_repeatable_marker_and_preservation(self):
        first = prepare_business(self.db)
        self.assertEqual(first["action"], "projected")
        self.assertEqual(first["counts"]["staging_assets"],
                         self.c.execute("SELECT count(*) FROM staging_assets").fetchone()[0])
        second = prepare_business(self.db)
        self.assertEqual(second["action"], "up_to_date")
        rows_before = {t: self.c.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                       for t in ("entities", "character_profiles", "skills", "entity_aliases")}
        # Add a revision -> digest changes -> projection re-syncs without rebuilding.
        _revise(self.c, "d-char", 2, {"entity_kind": "character", "canonical_name": "工具人物·二"}, "accepted", "修改")
        self.c.commit()
        third = prepare_business(self.db)
        self.assertEqual(third["action"], "projected")
        self.assertEqual(self.c.execute("SELECT name FROM entities WHERE id='cand_asset_d-char'").fetchone()[0],
                         "工具人物·二")
        self.assertEqual(self.c.execute("SELECT count(*) FROM staging_assets").fetchone()[0],
                         first["counts"]["staging_assets"])
        self.assertEqual(self.c.execute("SELECT count(*) FROM staging_asset_revisions WHERE asset_id='d-char'").fetchone()[0], 2)
        # Version/digest marker recorded in staging_import_runs.
        marker = self.c.execute("SELECT transform_version, summary_json FROM staging_import_runs WHERE id='temp-business-projection-v2'").fetchone()
        self.assertEqual(marker[0], "temp-business-projection-2.0")
        self.assertEqual(json.loads(marker[1])["source_digest"], third["source_digest"])
        # Existing user edits survive a forced re-projection.
        self.c.execute("UPDATE entities SET name='用户独立成果', metadata=json_set(metadata,'$.user_edited',1) WHERE id='cand_asset_d-char'")
        self.c.commit()
        prepare_business(self.db, force=True)
        self.assertEqual(self.c.execute("SELECT name FROM entities WHERE id='cand_asset_d-char'").fetchone()[0],
                         "用户独立成果")
        self._check()


if __name__ == "__main__":
    unittest.main()
