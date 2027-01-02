"""Targeted tests for HMS-DATA-ENGINE-005-FINAL cross-category projection fix.

Covers the externally reproduced cases and related combinations using a
throwaway Schema 9 copy of the pilot fixture (never the formal DB):

A. skill -> equipment (accepted): entity_type, business table, context and
   metadata are converted in place; the old business projection is removed.
B. profession_knowledge -> blueprint (rejected): the old skill projection is
   archived, metadata reflects the latest review state and the read-only
   candidate view no longer shows it as an unreviewed candidate.
C. duplicate / unsupported / pending / unconvertible accepted changes and
   unsafe conversions with existing references.
D. user-edited entities and existing references / original review history stay.
"""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.app import main
from backend.app.services import storage, temp_business as tb
from tools.migrate_schema9_temp import copy_and_migrate

FIXTURE = Path(__file__).resolve().parents[1].parent / "Staging" / "batches" / "pilot-001-100" / "data" / "hms.db"
PKG = "f" * 64
ROW_SHA = "a" * 64
EVID_SHA = "b" * 64
NOW = "2027-01-03T00:00:00+00:00"


def _asset(c, aid, local_id, kind, payload, *, chapters=None, source_refs=None,
           reference_candidates=None, row_sha=ROW_SHA):
    chapters = chapters or []
    source_refs = source_refs or []
    reference_candidates = reference_candidates or []
    original = {
        "asset_id": aid, "local_id": local_id, "kind": kind, "unit": "unit-1",
        "chapters": chapters, "source_refs": source_refs,
        "reference_candidates": reference_candidates,
        "locator": {"source_row_sha256": row_sha},
        "payload": payload,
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
    c.execute("INSERT INTO staging_asset_revisions(asset_id,revision,candidate_json,disposition,"
              "reason,edited_by,edited_at) VALUES(?,?,?,?,?,?,?)",
              (aid, 1, json.dumps(original, ensure_ascii=False), "unreviewed", None, "test", "t1"))


def _revise(c, aid, revision, candidate_payload, disposition, reason=None):
    original = json.loads(c.execute(
        "SELECT original_payload_json FROM staging_assets WHERE asset_id=?", (aid,)).fetchone()[0])
    original["payload"] = candidate_payload
    c.execute("INSERT INTO staging_asset_revisions(asset_id,revision,candidate_json,disposition,"
              "reason,edited_by,edited_at) VALUES(?,?,?,?,?,?,?)",
              (aid, revision, json.dumps(original, ensure_ascii=False),
               disposition, reason or "test-revised", "test", NOW))


class CrossCategoryFixture(unittest.TestCase):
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

    def _materialize(self):
        summary = tb.materialize(self.c)
        self.c.commit()
        return summary

    def _entity(self, eid):
        return self.c.execute("SELECT * FROM entities WHERE id=?", (eid,)).fetchone()

    def _meta(self, eid):
        return json.loads(self._entity(eid)["metadata"])

    def _check(self):
        self.assertEqual(self.c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(self.c.execute("PRAGMA foreign_key_check").fetchall(), [])
        main.check(self.c)

    def _candidate_view(self, **params):
        with patch.object(main, "connect", lambda path=None: storage.connect(self.db)):
            return main.temp_business_candidate_view(**params)


class CaseAAndBReproductionTests(CrossCategoryFixture):
    def setUp(self):
        super().setUp()
        _asset(self.c, "a-gedou", "SKILLENT-BASE-001", "ability_candidate", {
            "entity_kind": "skill", "name": "基础格斗", "canonical_name": "基础格斗",
            "aliases": ["格斗基础"], "source_type": "CANON_EXPLICIT", "evidence": "第3章",
        }, chapters=[3], source_refs=["EV-001"],
            reference_candidates=[{"source_id": "EV-001", "status": "local_unique"}])
        _asset(self.c, "a-dianzi", "SKILLENT-BASE-002", "ability_candidate", {
            "entity_kind": "profession_knowledge", "canonical_name": "基础虚拟电子技术",
            "source_type": "CANON_EXPLICIT",
        }, chapters=[47], source_refs=["EV-001"],
            reference_candidates=[{"source_id": "EV-001", "status": "local_unique"}])
        self._commit()

    def test_case_a_skill_to_equipment_conversion(self):
        self._materialize()
        eid = "cand_asset_a-gedou"
        ent = self._entity(eid)
        self.assertEqual(ent["entity_type"], "skill")
        self.assertEqual(self.c.execute(
            "SELECT skill_category FROM skills WHERE entity_id=?", (eid,)).fetchone()[0], "skill")
        self.assertIsNone(self.c.execute(
            "SELECT 1 FROM equipment WHERE entity_id=?", (eid,)).fetchone())

        _revise(self.c, "a-gedou", 2, {
            "entity_kind": "equipment", "canonical_name": "基础格斗",
            "aliases": ["格斗基础", "基础格斗术"], "quality_values": ["灰"],
            "source_type": "CANON_EXPLICIT", "evidence": "第3章",
        }, "accepted", "更正业务类别为装备")
        self._commit()
        s1 = self._materialize()
        ent = self._entity(eid)
        meta = self._meta(eid)
        self.assertEqual(ent["entity_type"], "equipment")
        self.assertEqual(ent["status"], "active")
        self.assertEqual((ent["source_type"], ent["canon_status"]), ("canon", "verified"))
        self.assertEqual(meta["business_category"], "equipment")
        self.assertEqual(meta["candidate_status"], "accepted")
        self.assertEqual(meta["source_revision"], 2)
        self.assertEqual(meta["projection_status"], "active")
        self.assertIsNone(self.c.execute(
            "SELECT 1 FROM skills WHERE entity_id=?", (eid,)).fetchone())
        self.assertIsNone(self.c.execute(
            "SELECT 1 FROM ability_definition_context WHERE entity_id=?", (eid,)).fetchone())
        eq = self.c.execute("SELECT * FROM equipment WHERE entity_id=?", (eid,)).fetchone()
        self.assertIsNotNone(eq)
        self.assertEqual(eq["quality"], "灰")
        ctx = self.c.execute(
            "SELECT item_kind FROM item_definition_context WHERE entity_id=?", (eid,)).fetchone()
        self.assertEqual(ctx[0], "equipment")
        snap = json.loads(self.c.execute(
            "SELECT snapshot_json FROM entity_versions WHERE entity_id=? AND version_number=1",
            (eid,)).fetchone()[0])
        self.assertEqual((snap["entity_type"], snap["status"]), ("equipment", "active"))
        # Repeat mapping is idempotent; no duplicate rows appear.
        counts1 = s1["temporary_entities"], self.c.execute("SELECT count(*) FROM equipment").fetchone()[0]
        s2 = self._materialize()
        self.assertEqual({k: v for k, v in s1.items() if k != "materialized_at"},
                         {k: v for k, v in s2.items() if k != "materialized_at"})
        self.assertEqual((s2["temporary_entities"], self.c.execute("SELECT count(*) FROM equipment").fetchone()[0]), counts1)
        # Revisions and immutable original payload are preserved.
        self.assertEqual(self.c.execute(
            "SELECT count(*) FROM staging_asset_revisions WHERE asset_id='a-gedou'").fetchone()[0], 2)
        original = json.loads(self.c.execute(
            "SELECT original_payload_json FROM staging_assets WHERE asset_id='a-gedou'").fetchone()[0])
        self.assertEqual(original["payload"]["entity_kind"], "skill")
        self._check()

    def test_case_b_profession_knowledge_to_blueprint_rejected(self):
        self._materialize()
        eid = "cand_asset_a-dianzi"
        ent = self._entity(eid)
        self.assertEqual(ent["entity_type"], "skill")
        self.assertEqual(self._meta(eid)["business_category"], "profession_knowledge")
        self.assertEqual(self.c.execute(
            "SELECT ability_kind FROM ability_definition_context WHERE entity_id=?",
            (eid,)).fetchone()[0], "knowledge")
        sources_before = self.c.execute(
            "SELECT count(*) FROM entity_sources WHERE entity_id=?", (eid,)).fetchone()[0]
        self.assertEqual(sources_before, 1)

        _revise(self.c, "a-dianzi", 2, {
            "entity_kind": "blueprint", "canonical_name": "基础虚拟电子技术",
            "source_type": "CANON_EXPLICIT",
        }, "rejected", "误分类图纸并拒绝")
        self._commit()
        self._materialize()
        ent = self._entity(eid)
        meta = self._meta(eid)
        self.assertEqual(ent["status"], "archived")
        self.assertEqual(meta["candidate_status"], "rejected")
        self.assertEqual(meta["business_category"], "blueprint")
        self.assertEqual(meta["source_revision"], 2)
        self.assertEqual(meta["projection_status"], "blocked")
        # Old skill projection exited active business scope (baseline row kept
        # only because main.check requires the structural type-table row).
        skill_row = self.c.execute(
            "SELECT skill_category FROM skills WHERE entity_id=?", (eid,)).fetchone()
        self.assertIsNotNone(skill_row)
        self.assertIsNone(skill_row[0])
        self.assertIsNone(self.c.execute(
            "SELECT 1 FROM ability_definition_context WHERE entity_id=?", (eid,)).fetchone())
        for table in ("equipment", "professions", "character_profiles"):
            self.assertIsNone(self.c.execute(
                f"SELECT 1 FROM {table} WHERE entity_id=?", (eid,)).fetchone())
        # Read-only candidate view excludes rejected blueprints.
        view = self._candidate_view()
        self.assertNotIn(eid, [x["asset_id"] for x in view["items"]])
        self.assertNotIn("基础虚拟电子技术", [x["name"] for x in view["items"]])
        status = tb.status(self.c)
        self.assertEqual(status["candidate_view_records"], 0)
        # Existing source references, revisions and original payload preserved.
        self.assertEqual(self.c.execute(
            "SELECT count(*) FROM entity_sources WHERE entity_id=?", (eid,)).fetchone()[0], 1)
        self.assertEqual(self.c.execute(
            "SELECT count(*) FROM staging_asset_revisions WHERE asset_id='a-dianzi'").fetchone()[0], 2)
        original = json.loads(self.c.execute(
            "SELECT original_payload_json FROM staging_assets WHERE asset_id='a-dianzi'").fetchone()[0])
        self.assertEqual(original["payload"]["entity_kind"], "profession_knowledge")
        self.assertEqual(self.c.execute(
            "SELECT count(*) FROM import_lineage WHERE target_kind='entity' AND target_id=?",
            (eid,)).fetchone()[0], 1)
        self._check()


class StateCombinationTests(CrossCategoryFixture):
    def setUp(self):
        super().setUp()
        assets = [
            ("a-dup", "L-DUP", "ability_candidate", {"entity_kind": "skill", "name": "重复技能"}),
            ("a-unsup", "L-UNSUP", "ability_candidate", {"entity_kind": "skill", "name": "不支持技能"}),
            ("a-blue-acc", "L-BLUEACC", "ability_candidate", {"entity_kind": "skill", "name": "验收图纸"}),
            ("a-rej-equip", "L-REJEQ", "ability_candidate", {"entity_kind": "skill", "name": "拒绝装备"}),
            ("a-pending", "L-PEND", "entity_candidate", {"entity_kind": "skill", "name": "归入组织"}),
            ("a-view-unrev", "L-VIEW1", "ability_candidate", {"entity_kind": "blueprint", "name": "未审核图纸"}),
            ("a-view-acc", "L-VIEW2", "ability_candidate", {"entity_kind": "blueprint", "name": "已接受图纸"}),
        ]
        for aid, lid, kind, payload in assets:
            _asset(self.c, aid, lid, kind, payload, chapters=[5], source_refs=["EV-001"],
                   reference_candidates=[{"source_id": "EV-001", "status": "local_unique"}])
        self._commit()

    def test_state_combinations_and_read_only_view(self):
        self._materialize()
        _revise(self.c, "a-dup", 2, {"entity_kind": "equipment", "name": "重复技能"}, "duplicate", "重复")
        _revise(self.c, "a-unsup", 2, {"entity_kind": "blueprint", "name": "不支持技能"}, "unsupported", "不支持")
        _revise(self.c, "a-blue-acc", 2, {"entity_kind": "blueprint", "name": "验收图纸"}, "accepted", "改为图纸")
        _revise(self.c, "a-rej-equip", 2, {"entity_kind": "equipment", "name": "拒绝装备"}, "rejected", "拒绝")
        _revise(self.c, "a-pending", 2, {"entity_kind": "organization", "name": "归入组织"}, "accepted", "改为组织")
        _revise(self.c, "a-view-acc", 2, {"entity_kind": "blueprint", "name": "已接受图纸"}, "accepted", "接受")
        self._commit()
        s1 = self._materialize()

        expectations = {
            "a-dup": ("archived", "duplicate", "equipment", "blocked", None),
            "a-unsup": ("archived", "unsupported", "blueprint", "blocked", None),
            "a-blue-acc": ("archived", "accepted", "blueprint", "pending_unsafe_conversion",
                           "no_safe_business_table:blueprint"),
            "a-rej-equip": ("archived", "rejected", "equipment", "blocked", None),
            "a-pending": ("archived", "accepted", None, "pending_unsafe_conversion",
                          "unsupported_business_category"),
        }
        for aid, (status, cand_status, category, proj_status, reason) in expectations.items():
            eid = "cand_asset_" + aid
            ent = self._entity(eid)
            meta = self._meta(eid)
            self.assertEqual(ent["status"], status, aid)
            self.assertEqual(ent["entity_type"], "skill", aid)
            self.assertEqual(meta["candidate_status"], cand_status, aid)
            self.assertEqual(meta["business_category"], category, aid)
            self.assertEqual(meta["projection_status"], proj_status, aid)
            self.assertEqual(meta["pending_reason"], reason, aid)
            self.assertEqual(meta["source_revision"], 2, aid)
            skill_row = self.c.execute(
                "SELECT skill_category FROM skills WHERE entity_id=?", (eid,)).fetchone()
            self.assertIsNotNone(skill_row, aid)
            self.assertIsNone(skill_row[0], aid)
            self.assertIsNone(self.c.execute(
                "SELECT 1 FROM ability_definition_context WHERE entity_id=?", (eid,)).fetchone(), aid)
            for table in ("equipment", "professions", "character_profiles"):
                self.assertIsNone(self.c.execute(
                    f"SELECT 1 FROM {table} WHERE entity_id=?", (eid,)).fetchone(), (aid, table))
        # Read-only view: blocked hidden; accepted/unreviewed show real status.
        view = self._candidate_view()
        by_name = {x["name"]: x for x in view["items"]}
        self.assertNotIn("不支持技能", by_name)
        self.assertEqual(view["total"], 3)
        self.assertEqual(by_name["验收图纸"]["candidate_status"], "accepted")
        self.assertEqual(by_name["已接受图纸"]["candidate_status"], "accepted")
        self.assertEqual(by_name["未审核图纸"]["candidate_status"], "unreviewed")
        self.assertEqual(by_name["验收图纸"]["revision"], 2)
        st = tb.status(self.c)
        self.assertEqual(st["candidate_view_records"], 3)
        self.assertEqual(st["blocked_by_disposition"], 3)
        # Repeat is idempotent.
        s2 = self._materialize()
        self.assertEqual({k: v for k, v in s1.items() if k != "materialized_at"},
                         {k: v for k, v in s2.items() if k != "materialized_at"})
        self._check()


class PreserveReferencesAndUserEditTests(CrossCategoryFixture):
    def setUp(self):
        super().setUp()
        _asset(self.c, "a-char", "L-CHAR", "entity_candidate",
               {"entity_kind": "character", "canonical_name": "测试人物"})
        _asset(self.c, "a-ref", "L-REF", "ability_candidate",
               {"entity_kind": "skill", "name": "被引用技能"},
               chapters=[3], source_refs=["EV-001"],
               reference_candidates=[{"source_id": "EV-001", "status": "local_unique"}])
        _asset(self.c, "a-edit", "L-EDIT", "ability_candidate",
               {"entity_kind": "skill", "name": "用户编辑技能"},
               chapters=[3], source_refs=["EV-001"],
               reference_candidates=[{"source_id": "EV-001", "status": "local_unique"}])
        _asset(self.c, "a-conv", "L-CONV", "ability_candidate", {
            "entity_kind": "skill", "canonical_name": "转换技能",
            "aliases": ["旧别名", "共享别名"],
        }, chapters=[3], source_refs=["EV-001"],
            reference_candidates=[{"source_id": "EV-001", "status": "local_unique"}])
        self._commit()

    def test_unsafe_reference_user_edit_and_safe_conversion_preservation(self):
        self._materialize()
        char_eid = "cand_asset_a-char"
        ref_eid = "cand_asset_a-ref"
        edit_eid = "cand_asset_a-edit"
        conv_eid = "cand_asset_a-conv"
        self.c.execute(
            "INSERT INTO narrative_possessions(id,character_id,definition_id,definition_version,"
            "possession_kind,identity_status,created_at) VALUES(?,?,?,?,?,?,?)",
            ("cand_pos_manual-ref", char_eid, ref_eid, None, "ability", "candidate", NOW))
        self.c.execute(
            "UPDATE entities SET name='用户独立改名', metadata=json_set(metadata,'$.user_edited',1) "
            "WHERE id=?", (edit_eid,))
        self.c.execute("INSERT INTO entity_aliases(entity_id,alias) VALUES(?,?)",
                       (conv_eid, "用户自加别名"))
        self._commit()

        _revise(self.c, "a-ref", 2, {"entity_kind": "equipment", "name": "被引用技能"}, "accepted", "改装备")
        _revise(self.c, "a-edit", 2, {"entity_kind": "equipment", "name": "用户编辑技能"}, "accepted", "改装备")
        _revise(self.c, "a-conv", 2, {
            "entity_kind": "equipment", "canonical_name": "转换装备",
            "aliases": ["新别名"], "quality": "蓝",
        }, "accepted", "改装备")
        self._commit()
        self._materialize()

        # Unsafe conversion with existing possession reference -> archived pending.
        ref_ent = self._entity(ref_eid)
        ref_meta = self._meta(ref_eid)
        self.assertEqual((ref_ent["status"], ref_ent["entity_type"]), ("archived", "skill"))
        self.assertEqual(ref_meta["candidate_status"], "accepted")
        self.assertEqual(ref_meta["business_category"], "equipment")
        self.assertEqual(ref_meta["projection_status"], "pending_unsafe_conversion")
        self.assertTrue(ref_meta["pending_reason"].startswith(
            "unsafe_business_conversion:narrative_possession_reference"), ref_meta["pending_reason"])
        self.assertIsNone(self.c.execute(
            "SELECT skill_category FROM skills WHERE entity_id=?", (ref_eid,)).fetchone()[0])
        self.assertIsNone(self.c.execute(
            "SELECT 1 FROM equipment WHERE entity_id=?", (ref_eid,)).fetchone())
        possession = self.c.execute(
            "SELECT definition_id, possession_kind FROM narrative_possessions WHERE id='cand_pos_manual-ref'").fetchone()
        self.assertEqual((possession["definition_id"], possession["possession_kind"]),
                         (ref_eid, "ability"))

        # User-edited entity is untouched.
        edit_ent = self._entity(edit_eid)
        self.assertEqual((edit_ent["status"], edit_ent["entity_type"], edit_ent["name"]),
                         ("active", "skill", "用户独立改名"))
        self.assertEqual(self.c.execute(
            "SELECT skill_category FROM skills WHERE entity_id=?", (edit_eid,)).fetchone()[0], "skill")
        self.assertIsNone(self.c.execute(
            "SELECT 1 FROM equipment WHERE entity_id=?", (edit_eid,)).fetchone())

        # Safe conversion preserves entity id, references, lineage, user alias.
        conv_ent = self._entity(conv_eid)
        self.assertEqual((conv_ent["entity_type"], conv_ent["status"]), ("equipment", "active"))
        self.assertIsNone(self.c.execute(
            "SELECT 1 FROM skills WHERE entity_id=?", (conv_eid,)).fetchone())
        eq = self.c.execute("SELECT quality FROM equipment WHERE entity_id=?", (conv_eid,)).fetchone()
        self.assertEqual(eq[0], "蓝")
        aliases = {r[0] for r in self.c.execute(
            "SELECT alias FROM entity_aliases WHERE entity_id=?", (conv_eid,))}
        self.assertIn("用户自加别名", aliases)
        self.assertIn("新别名", aliases)
        self.assertNotIn("旧别名", aliases)
        self.assertEqual(self.c.execute(
            "SELECT count(*) FROM entity_sources WHERE entity_id=?", (conv_eid,)).fetchone()[0], 1)
        self.assertEqual(self.c.execute(
            "SELECT count(*) FROM import_lineage WHERE target_kind='entity' AND target_id=?",
            (conv_eid,)).fetchone()[0], 2)
        self.assertEqual(self.c.execute(
            "SELECT count(*) FROM staging_asset_revisions WHERE asset_id IN ('a-conv','a-ref')").fetchone()[0], 4)
        original = json.loads(self.c.execute(
            "SELECT original_payload_json FROM staging_assets WHERE asset_id='a-conv'").fetchone()[0])
        self.assertEqual(original["payload"]["entity_kind"], "skill")
        self._check()


if __name__ == "__main__":
    unittest.main()
