"""Unit tests for the technical-kind -> registry-kind resolver.

The full-book extraction stores technical staging kinds (entity_candidate,
profession_candidate, ability_candidate, item_candidate, ...) while the
promotion registry only declares the four business kinds
(character/profession/skill/equipment). resolve_registry_kind / registry_semantics
bridge the two driven by the candidate's explicit business semantics
(payload.entity_kind / entity_type): skill-family subtypes share the skill
definition family while keeping their explicit subtype; unsupported subtypes
(blueprint / consumable / material / plain item / ...) and ambiguous
classifications stay blocked with an explicit reason; a bare technical kind
without semantics is never force-guessed. The latest candidate revision's
classification wins over the original payload.
"""
from __future__ import annotations

import unittest

from backend.app.services import promotion_mapping as pm


class ResolveRegistryKindTests(unittest.TestCase):
    def test_entity_candidate_character(self):
        self.assertEqual(pm.resolve_registry_kind("entity_candidate",
                                                  {"payload": {"entity_type": "Character"}}),
                         "character")

    def test_entity_candidate_entity_kind_takes_precedence_and_is_case_insensitive(self):
        self.assertEqual(pm.resolve_registry_kind("entity_candidate",
                                                  {"payload": {"entity_kind": "SKILL",
                                                               "entity_type": "character"}}),
                         "skill")

    def test_entity_candidate_top_level_payload(self):
        self.assertEqual(pm.resolve_registry_kind("entity_candidate",
                                                  {"entity_type": "Equipment"}),
                         "equipment")

    def test_entity_candidate_unsupported_entity_types_are_none(self):
        # blueprint / consumable / material / plain item … are explicit but not
        # registry-promotable: blocked, never coerced into a registry kind.
        for et in ("race", "faction", "organization", "location", "concept",
                   "civilization", "blueprint", "creature", "technology", "quest",
                   "item", "material", "robot"):
            self.assertIsNone(pm.resolve_registry_kind("entity_candidate",
                                                       {"payload": {"entity_type": et}}),
                              f"entity_type={et!r} must not be mapped")

    def test_entity_candidate_skill_family_subtypes_share_skill_family(self):
        # 技能/专长/天赋/职业知识 share the skill definition family; the explicit
        # subtype is retained in the semantics result, not erased.
        for et, subtype in (("skill", "skill"), ("ability", "ability"),
                            ("specialty", "specialty"), ("talent", "talent"),
                            ("knowledge", "profession_knowledge")):
            sem = pm.registry_semantics("entity_candidate",
                                        {"payload": {"entity_type": et}})
            self.assertEqual(sem["registry_kind"], "skill", f"entity_type={et!r}")
            self.assertEqual(sem["semantic_subtype"], subtype, f"entity_type={et!r}")

    def test_entity_candidate_ambiguous_classification_is_blocked(self):
        sem = pm.registry_semantics("entity_candidate", {"payload": {"entity_type": "Equipment/Item"}})
        self.assertIsNone(sem["registry_kind"])
        self.assertEqual(sem["blocker_code"], "ambiguous_semantic_classification")

    def test_entity_candidate_missing_entity_type_is_none(self):
        self.assertIsNone(pm.resolve_registry_kind("entity_candidate", {"payload": {}}))
        self.assertIsNone(pm.resolve_registry_kind("entity_candidate", None))
        self.assertIsNone(pm.resolve_registry_kind("entity_candidate", "not-a-dict"))

    def test_technical_kinds_require_explicit_business_semantics(self):
        # 仅有技术外层 kind、缺少业务语义：不猜测（HMS-DATA-ENGINE-004-R1 任务 A-7）。
        for kind in ("profession_candidate", "ability_candidate", "item_candidate"):
            sem = pm.registry_semantics(kind, {"payload": {}})
            self.assertIsNone(sem["registry_kind"], kind)
            self.assertEqual(sem["blocker_code"], "missing_business_semantics", kind)

    def test_technical_kind_semantics_drive_mapping(self):
        self.assertEqual(pm.resolve_registry_kind(
            "ability_candidate", {"payload": {"entity_kind": "profession_knowledge"}}), "skill")
        self.assertEqual(pm.resolve_registry_kind(
            "ability_candidate", {"payload": {"entity_kind": "specialty"}}), "skill")
        self.assertEqual(pm.resolve_registry_kind(
            "item_candidate", {"payload": {"entity_kind": "equipment"}}), "equipment")
        self.assertEqual(pm.resolve_registry_kind(
            "profession_candidate", {"payload": {"entity_kind": "profession"}}), "profession")

    def test_blueprint_is_never_skill(self):
        # 外部 ChatGPT 复现：轻装动力臂图纸（ability_candidate + entity_kind=blueprint）
        # 曾被映射为 skill。blueprint 明确阻断，不得映射。
        sem = pm.registry_semantics("ability_candidate", {"payload": {"entity_kind": "blueprint"}})
        self.assertIsNone(sem["registry_kind"])
        self.assertEqual(sem["blocker_code"], "unsupported_semantic_subtype")
        self.assertEqual(sem["semantic_subtype"], "blueprint")

    def test_consumable_and_material_are_never_equipment(self):
        # 外部 ChatGPT 复现：瓦尔基里溶液（consumable）、泰铂合金（material）
        # 曾被映射为 equipment。明确阻断，不得映射。
        for ek in ("consumable", "material", "item"):
            sem = pm.registry_semantics("item_candidate", {"payload": {"entity_kind": ek}})
            self.assertIsNone(sem["registry_kind"], ek)
            self.assertEqual(sem["blocker_code"], "unsupported_semantic_subtype", ek)

    def test_ambiguous_compound_subtypes_stay_pending(self):
        for ek in ("blueprint_or_equipment",):
            sem = pm.registry_semantics("item_candidate", {"payload": {"entity_kind": ek}})
            self.assertIsNone(sem["registry_kind"], ek)
            self.assertEqual(sem["blocker_code"], "ambiguous_semantic_classification", ek)

    def test_candidate_revision_classification_wins_over_original(self):
        # 最新候选修订的明确分类优先；原始 entity_kind 不得覆盖候选修订。
        sem = pm.registry_semantics("item_candidate",
                                    {"payload": {"entity_kind": "consumable"}},
                                    {"payload": {"entity_kind": "equipment"}})
        self.assertIsNone(sem["registry_kind"])
        self.assertEqual(sem["semantic_source"], "candidate")

        sem = pm.registry_semantics("ability_candidate",
                                    {"payload": {"entity_type": "blueprint"}},
                                    {"payload": {"entity_kind": "skill"}})
        self.assertIsNone(sem["registry_kind"])
        self.assertEqual(sem["semantic_source"], "candidate")

    def test_original_payload_is_fallback_only(self):
        # 候选修订未提供分类时才读取原始资料的明确分类。
        sem = pm.registry_semantics("item_candidate", {"payload": {}},
                                    {"payload": {"entity_kind": "equipment"}})
        self.assertEqual(sem["registry_kind"], "equipment")
        self.assertEqual(sem["semantic_source"], "original")

        sem = pm.registry_semantics("ability_candidate", None,
                                    {"payload": {"entity_kind": "profession_knowledge"}})
        self.assertEqual(sem["registry_kind"], "skill")
        self.assertEqual(sem["semantic_source"], "original")
        self.assertEqual(sem["semantic_subtype"], "profession_knowledge")

    def test_unrecognized_token_does_not_mask_sibling_field(self):
        # entity_type=AB（占位值）不屏蔽同层干净的 entity_type。
        sem = pm.registry_semantics("ability_candidate",
                                    {"payload": {"entity_kind": "AB", "entity_type": "skill"}})
        self.assertEqual(sem["registry_kind"], "skill")
        self.assertEqual(sem["semantic_subtype"], "skill")

    def test_non_promotable_kinds_are_none(self):
        for kind in ("character_snapshot", "growth_event", "acquisition_candidate",
                     "ability_instance_candidate", "item_instance_candidate",
                     "fact_observation", "source_evidence", "raw_record",
                     "mechanism_observation", "review_issue", "conflict",
                     "legacy_skill_projection"):
            self.assertIsNone(pm.resolve_registry_kind(kind, {"payload": {"entity_type": "character"}}),
                              f"kind={kind!r} must not be mapped through the entity registry")

    def test_business_kind_passthrough(self):
        for kind in ("character", "profession", "skill", "equipment"):
            self.assertEqual(pm.resolve_registry_kind(kind), kind)

    def test_empty_kind_is_none(self):
        self.assertIsNone(pm.resolve_registry_kind(None))
        self.assertIsNone(pm.resolve_registry_kind(""))

    def test_get_kind_mapping_uses_resolved_kind(self):
        # entity_candidate alone is not a registry kind; resolving first yields
        # a real mapping. This guards against silently classifying everything as
        # missing_kind_mapping.
        self.assertIsNone(pm.get_kind_mapping("entity_candidate"))
        resolved = pm.resolve_registry_kind("entity_candidate",
                                            {"payload": {"entity_type": "character"}})
        self.assertIsNotNone(pm.get_kind_mapping(resolved))

    def test_registry_semantics_never_mutates_payloads(self):
        cand = {"payload": {"entity_kind": "blueprint"}}
        orig = {"payload": {"entity_kind": "equipment"}}
        pm.registry_semantics("item_candidate", cand, orig)
        self.assertEqual(cand, {"payload": {"entity_kind": "blueprint"}})
        self.assertEqual(orig, {"payload": {"entity_kind": "equipment"}})


if __name__ == "__main__":
    unittest.main()
