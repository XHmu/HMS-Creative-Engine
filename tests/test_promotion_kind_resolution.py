"""Unit tests for the technical-kind -> registry-kind resolver.

The full-book extraction stores technical staging kinds (entity_candidate,
profession_candidate, ability_candidate, item_candidate, ...) while the
promotion registry only declares the four business kinds
(character/profession/skill/equipment). resolve_registry_kind bridges the two
without name inference or new mappings; kinds that intentionally promote
through their own paths (character_snapshots / character_growth / growth_import
/ ability_import) resolve to None and stay blocked.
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

    def test_entity_candidate_unmapped_entity_type_is_none(self):
        for et in ("race", "faction", "organization", "location", "concept",
                   "civilization", "blueprint", "creature", "technology", "quest"):
            self.assertIsNone(pm.resolve_registry_kind("entity_candidate",
                                                       {"payload": {"entity_type": et}}),
                              f"entity_type={et!r} must not be mapped")

    def test_entity_candidate_missing_entity_type_is_none(self):
        self.assertIsNone(pm.resolve_registry_kind("entity_candidate", {"payload": {}}))
        self.assertIsNone(pm.resolve_registry_kind("entity_candidate", None))
        self.assertIsNone(pm.resolve_registry_kind("entity_candidate", "not-a-dict"))

    def test_technical_kinds_map_to_registry(self):
        self.assertEqual(pm.resolve_registry_kind("profession_candidate"), "profession")
        self.assertEqual(pm.resolve_registry_kind("ability_candidate"), "skill")
        self.assertEqual(pm.resolve_registry_kind("item_candidate"), "equipment")

    def test_technical_kinds_ignore_payload(self):
        # profession_candidate does not consult payload entity_type.
        self.assertEqual(pm.resolve_registry_kind("profession_candidate",
                                                  {"payload": {"entity_type": "race"}}),
                         "profession")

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


if __name__ == "__main__":
    unittest.main()
