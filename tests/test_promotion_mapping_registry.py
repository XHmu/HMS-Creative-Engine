"""Contract-consistency tests for the versioned mapping registry.

Covers docs/review/HMS-PARALLEL-005/映射注册表-合同.md §7:
 - JSON parses, registry_version supported
 - each kind's entity_type ∈ ENTITY_TYPES, dedicated_table ∈ TYPES.values() ∩ schema.sql
 - each field mapping's target table/column exists in schema.sql and cites a source
 - unknown kinds (candidate/main/snapshot/growth) are NOT enabled
 - loader rejects corrupt / wrong-version / drifted JSON (no silent heuristic fallback)
 - enabled field mappings exactly match main.FIELDS (no drift)
"""
import copy
import json
import unittest
from pathlib import Path

from backend.app import main
from backend.app.services import promotion_mapping as pm


class RegistryContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reg = pm.load()

    def test_registry_version_supported(self):
        self.assertEqual(self.reg["registry_version"], "1.3.0")
        self.assertEqual(self.reg["schema_version"], 9)
        self.assertTrue(self.reg["sources"])
        self.assertEqual(self.reg["registry_id"], "hms-staging-to-formal-mapping")

    def test_enabled_kinds(self):
        self.assertEqual(set(self.reg["kinds"]), {"character", "profession", "skill", "equipment"})

    def test_unknown_kinds_not_enabled(self):
        for kind in ("candidate", "main", "snapshot", "growth", "location", "race", ""):
            self.assertIsNone(pm.get_kind_mapping(kind), f"kind {kind!r} must not be mapped")
            self.assertFalse(pm.is_supported_kind(kind))

    def test_kind_mapping_matches_types(self):
        for kind, entity_type, table in [("character", "character", "character_profiles"),
                                         ("profession", "profession", "professions"),
                                         ("skill", "skill", "skills"),
                                         ("equipment", "equipment", "equipment")]:
            m = pm.get_kind_mapping(kind)
            self.assertIsNotNone(m, kind)
            self.assertEqual(m["entity_type"], entity_type)
            self.assertEqual(m["dedicated_table"], table)
            self.assertIn(table, main.TYPES.values())
            self.assertEqual(m["universal_tables"],
                             ["entities", "entity_aliases", "entity_sources", "field_provenance", "entity_relations"])

    def test_field_mapping_covers_fields_and_shared(self):
        for et in ("character", "profession", "skill", "equipment"):
            m = pm.get_kind_mapping(et)
            keys = set(m["field_mapping"].keys())
            self.assertTrue(set(main.FIELDS[et]) <= keys, f"{et} missing FIELDS")
            for shared in ("name", "description", "source_type", "canon_status"):
                self.assertIn(shared, keys)
                self.assertEqual(m["field_mapping"][shared]["target_table"], "entities")
            for f in main.FIELDS[et]:
                self.assertEqual(m["field_mapping"][f]["target_table"], m["dedicated_table"])
                self.assertEqual(m["field_mapping"][f]["target_column"], f)
                self.assertIn(m["field_mapping"][f]["source"], self.reg["sources"])

    def test_classify_candidate_fields(self):
        mapped, unmapped = pm.classify_candidate_fields("character", {"name": "x", "gender": "f", "weird": 1})
        self.assertEqual(mapped, {"name", "gender"})
        self.assertEqual(unmapped, {"weird"})

    def test_formal_tables_projection_from_registry(self):
        ft = pm.formal_tables_for_kind("character")
        self.assertTrue(ft["mapping_defined"])
        self.assertEqual(ft["kind_specific"], ["character_profiles"])
        self.assertEqual(len(ft["universal"]), 5)
        unknown = pm.formal_tables_for_kind("candidate")
        self.assertFalse(unknown["mapping_defined"])
        self.assertEqual(unknown["universal"], [])
        self.assertEqual(unknown["kind_specific"], [])

    def test_validate_rejects_unknown_entity_type(self):
        bad = copy.deepcopy(self.reg)
        bad["kinds"]["character"]["entity_type"] = "not_a_type"
        with self.assertRaises(pm.RegistryError):
            pm._validate(bad)

    def test_validate_rejects_field_drift(self):
        bad = copy.deepcopy(self.reg)
        bad["kinds"]["character"]["detail_fields"].pop("gender")
        with self.assertRaises(pm.RegistryError):
            pm._validate(bad)

    def test_validate_rejects_untargeted_column(self):
        bad = copy.deepcopy(self.reg)
        bad["kinds"]["character"]["detail_fields"]["gender"]["target_column"] = "nonexistent_col"
        with self.assertRaises(pm.RegistryError):
            pm._validate(bad)

    def test_validate_rejects_unsupported_major_version(self):
        bad = copy.deepcopy(self.reg)
        bad["registry_version"] = "9.0.0"
        with self.assertRaises(pm.RegistryError):
            pm._validate(bad)

    def test_validate_rejects_missing_source_citation(self):
        bad = copy.deepcopy(self.reg)
        bad["kinds"]["character"]["detail_fields"]["gender"]["source"] = "nonexistent_source"
        with self.assertRaises(pm.RegistryError):
            pm._validate(bad)

    def test_registry_file_is_valid_json_on_disk(self):
        raw = Path(pm._REGISTRY_PATH).read_text(encoding="utf-8")
        data = json.loads(raw)
        self.assertEqual(data["registry_version"], self.reg["registry_version"])

    def test_every_field_has_q6_declarations(self):
        from backend.app.services import promotion_normalization as pn
        for kind in self.reg["kinds"]:
            m = pm.get_kind_mapping(kind)
            for field, spec in m["field_mapping"].items():
                for key in ("normalization_version", "input_type", "target_type", "failure_behavior"):
                    self.assertIn(key, spec, f"{kind}.{field} missing {key}")
                self.assertIn(spec["normalization"], pn.SUPPORTED_NORMALIZATIONS, f"{kind}.{field}")
                self.assertEqual(spec["failure_behavior"], "block", f"{kind}.{field}")
                exp_in, exp_tgt = pn.NORMALIZATION_TYPES[spec["normalization"]]
                self.assertEqual(spec["input_type"], exp_in, f"{kind}.{field} input_type")
                self.assertEqual(spec["target_type"], exp_tgt, f"{kind}.{field} target_type")

    def test_validate_rejects_missing_normalization_declaration(self):
        bad = copy.deepcopy(self.reg)
        bad["shared_entity_fields"]["name"].pop("normalization_version")
        with self.assertRaises(pm.RegistryError):
            pm._validate(bad)

    def test_validate_rejects_unsupported_normalization(self):
        bad = copy.deepcopy(self.reg)
        bad["shared_entity_fields"]["name"]["normalization"] = "weird_norm"
        with self.assertRaises(pm.RegistryError):
            pm._validate(bad)

    def test_validate_rejects_unsupported_failure_behavior(self):
        bad = copy.deepcopy(self.reg)
        bad["shared_entity_fields"]["name"]["failure_behavior"] = "ignore"
        with self.assertRaises(pm.RegistryError):
            pm._validate(bad)

    def test_validate_rejects_input_target_type_mismatch(self):
        bad = copy.deepcopy(self.reg)
        bad["shared_entity_fields"]["name"]["input_type"] = "int"
        with self.assertRaises(pm.RegistryError):
            pm._validate(bad)

    def test_validate_rejects_missing_registry_id(self):
        bad = copy.deepcopy(self.reg)
        bad.pop("registry_id")
        with self.assertRaises(pm.RegistryError):
            pm._validate(bad)

    def test_enums_section_declared_and_complete(self):
        enums = self.reg["enums"]
        self.assertEqual(set(enums),
                         {"SOURCE_TYPES", "STATUS", "EVIDENCE_TYPES", "RELATION_DIRECTIONS", "AUTH_SOURCE"})
        for name, entry in enums.items():
            for key in ("version", "values", "source_ref", "normalization", "unknown_value_failure_behavior"):
                self.assertIn(key, entry, f"enum {name} missing {key}")
            self.assertEqual(entry["normalization"], "exact")
            self.assertEqual(entry["unknown_value_failure_behavior"], "block")
            if hasattr(main, name):
                self.assertEqual(set(entry["values"]), set(getattr(main, name)))
            self.assertIn(entry["source_ref"], self.reg["sources"])

    def test_validate_rejects_missing_enums(self):
        bad = copy.deepcopy(self.reg)
        bad.pop("enums")
        with self.assertRaises(pm.RegistryError):
            pm._validate(bad)

    def test_validate_rejects_incomplete_enum_declaration(self):
        bad = copy.deepcopy(self.reg)
        bad["enums"]["SOURCE_TYPES"].pop("values")
        with self.assertRaises(pm.RegistryError):
            pm._validate(bad)

    def test_validate_rejects_undeclared_enum_reference(self):
        from backend.app.services import promotion_normalization as pn
        bad = copy.deepcopy(self.reg)
        bad["shared_entity_fields"]["source_type"]["normalization"] = "enum(FOO)"
        # FOO is not declared in enums → the field-token check rejects it even
        # though enum(...) tokens are accepted generically when declared.
        with self.assertRaises(pm.RegistryError):
            pm._validate(bad)

    def test_validate_rejects_enum_value_drift(self):
        bad = copy.deepcopy(self.reg)
        bad["enums"]["SOURCE_TYPES"]["values"] = ["canon", "derived"]  # missing fanmade/modified
        with self.assertRaises(pm.RegistryError):
            pm._validate(bad)

    def test_new_enum_must_be_declared_before_use(self):
        # Adding a brand-new enum declaration is allowed; referencing it in a
        # field is allowed only when declared. Undeclared → RegistryError.
        bad = copy.deepcopy(self.reg)
        bad["enums"]["NEW_ENUM"] = {
            "version": "1.0.0", "values": ["a", "b"], "source_ref": "main_constants",
            "normalization": "exact", "unknown_value_failure_behavior": "block"}
        # main has no NEW_ENUM, so drift guard is skipped (no main attr); this validates OK.
        pm._validate(bad)
        bad2 = copy.deepcopy(bad)
        bad2["shared_entity_fields"]["source_type"]["normalization"] = "enum(NEW_ENUM)"
        pm._validate(bad2)  # declared → accepted
        bad3 = copy.deepcopy(bad)
        bad3["shared_entity_fields"]["source_type"]["normalization"] = "enum(NOT_DECLARED)"
        with self.assertRaises(pm.RegistryError):
            pm._validate(bad3)

    def test_structure_fields_declared_for_four_structures(self):
        sf = self.reg["structure_fields"]
        self.assertEqual(set(sf), {"aliases", "sources", "provenance", "relations"})
        expected = {
            "aliases": "entity_aliases", "sources": "entity_sources",
            "provenance": "field_provenance", "relations": "entity_relations",
        }
        for name, ttable in expected.items():
            entry = sf[name]
            for key in ("target_table", "entity_ref_column", "cardinality", "row_shape",
                        "write_semantics", "normalization_version", "failure_behavior",
                        "source", "fields"):
                self.assertIn(key, entry, f"structure {name} missing {key}")
            self.assertEqual(entry["target_table"], ttable)
            self.assertEqual(entry["cardinality"], "list")
            self.assertEqual(entry["write_semantics"], "replace")
            self.assertEqual(entry["failure_behavior"], "block")
            self.assertTrue(entry["fields"])
            for field, fspec in entry["fields"].items():
                for key in ("target_column", "type", "nullable", "normalization",
                            "normalization_version", "input_type", "target_type",
                            "failure_behavior", "source"):
                    self.assertIn(key, fspec, f"structure {name}.{field} missing {key}")

    def test_classify_structure_keys_are_mapped_not_unmapped(self):
        cand = {"name": "x", "gender": "f", "weird": 1,
                "aliases": ["a"], "sources": [], "provenance": [], "relations": []}
        mapped, unmapped = pm.classify_candidate_fields("character", cand)
        for f in ("aliases", "sources", "provenance", "relations", "name", "gender"):
            self.assertIn(f, mapped)
        self.assertEqual(unmapped, {"weird"})

    def test_validate_rejects_missing_structure_fields(self):
        bad = copy.deepcopy(self.reg)
        bad.pop("structure_fields")
        with self.assertRaises(pm.RegistryError):
            pm._validate(bad)

    def test_validate_rejects_structure_unknown_target_table(self):
        bad = copy.deepcopy(self.reg)
        bad["structure_fields"]["aliases"]["target_table"] = "nonexistent_table"
        with self.assertRaises(pm.RegistryError):
            pm._validate(bad)

    def test_validate_rejects_structure_unknown_target_column(self):
        bad = copy.deepcopy(self.reg)
        bad["structure_fields"]["aliases"]["fields"]["alias"]["target_column"] = "nope"
        with self.assertRaises(pm.RegistryError):
            pm._validate(bad)

    def test_validate_rejects_structure_undeclared_enum(self):
        bad = copy.deepcopy(self.reg)
        bad["structure_fields"]["sources"]["fields"]["evidence_type"]["normalization"] = "enum(NOT_DECLARED)"
        with self.assertRaises(pm.RegistryError):
            pm._validate(bad)

    def test_validate_rejects_structure_bad_fk_ref(self):
        bad = copy.deepcopy(self.reg)
        bad["structure_fields"]["sources"]["fields"]["source_id"]["fk_ref"] = {
            "table": "no_such_table", "column": "id"}
        with self.assertRaises(pm.RegistryError):
            pm._validate(bad)

    def test_validate_rejects_structure_bad_write_semantics(self):
        bad = copy.deepcopy(self.reg)
        bad["structure_fields"]["aliases"]["write_semantics"] = "append"
        with self.assertRaises(pm.RegistryError):
            pm._validate(bad)


if __name__ == "__main__":
    unittest.main(verbosity=2)
