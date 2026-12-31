"""Phase-9 (HMS-PARALLEL-009) decision-consistency tests.

Machine-checkable assertions of the ChatGPT adjudications for U-01..U-13
that are expressible against the registry + code. Documents the adjudications
as invariants so a future drift is caught by the regression suite.

Adjudication source: docs/review/HMS-PARALLEL-009/未决结构裁决记录.md
"""
import copy
import unittest

from backend.app.services import promotion_mapping as pm
from backend.app.services import promotion_normalization as pn


class Phase9DecisionConsistencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reg = pm.load()

    # U-01 (phase 12 / v1.3.0): aliases/sources/provenance/relations are now
    # declared in registry.structure_fields → mapped, not unmapped_field.
    # Legal structures pass validation; illegal ones produce structure_invalid
    # errors (blocked). Never dropped, never JSON-stuffed, never guessed.
    # (Phase 9 invariant "remain unmapped" is superseded by Q-U01-1/2; see
    # docs/review/HMS-PARALLEL-011 owner-14项裁决记录 and the v1 spec.)
    def test_u01_structure_fields_are_mapped_and_validated(self):
        structure_fields = {"aliases", "sources", "provenance", "relations"}
        for kind in ("character", "profession", "skill", "equipment"):
            with self.subTest(kind=kind):
                mapped, unmapped = pm.classify_candidate_fields(
                    kind, {"name": "x", **{f: [] for f in structure_fields}})
                self.assertIn("name", mapped)
                self.assertTrue(structure_fields <= mapped,
                                f"{kind}: {structure_fields - mapped} must be mapped")
                self.assertFalse(structure_fields & unmapped,
                                 f"{kind}: {structure_fields & unmapped} must not be unmapped")
        # an illegal structure produces structure_invalid, never silent drop
        rows, errs = pn.normalize_structures("character", {"sources": [{"x": 1}]})
        self.assertTrue(any(e["code"] == "structure_invalid" for e in errs))

    # U-02: only the four registry kinds are authoritative; kind→entity_type 1:1.
    def test_u02_only_four_kinds_authoritative(self):
        self.assertEqual(set(self.reg["kinds"]),
                         {"character", "profession", "skill", "equipment"})
        for kind in ("character", "profession", "skill", "equipment"):
            m = pm.get_kind_mapping(kind)
            self.assertEqual(m["entity_type"], kind)
        for kind in ("candidate", "main", "snapshot", "growth", "location", "race"):
            self.assertFalse(pm.is_supported_kind(kind))
            self.assertIsNone(pm.get_kind_mapping(kind))

    # U-04: every declared field states normalization / version / input & target
    # type / failure behavior; apply() only executes declared rules.
    def test_u04_every_field_declares_normalization_contract(self):
        required = {"normalization", "normalization_version",
                    "input_type", "target_type", "failure_behavior"}
        for kind in ("character", "profession", "skill", "equipment"):
            m = pm.get_kind_mapping(kind)
            for fname, fdef in m["field_mapping"].items():
                with self.subTest(kind=kind, field=fname):
                    missing = required - set(fdef)
                    self.assertFalse(missing, f"{kind}.{fname} missing {missing}")
                    self.assertIn(fdef["failure_behavior"], {"block", "drop", "keep"})

    # U-05: enum value sets are versioned; unknown value is rejected (block).
    def test_u05_enum_unknown_value_rejected(self):
        self.assertEqual(self.reg["registry_version"], "1.3.0")
        with self.assertRaises(pn.NormalizationError):
            pn.normalize_value("enum(SOURCE_TYPES)", "not_a_real_source_type")
        with self.assertRaises(pn.NormalizationError):
            pn.normalize_value("enum(EVIDENCE_TYPES)", "not_an_evidence_type")
        with self.assertRaises(pn.NormalizationError):
            pn.normalize_value("enum(RELATION_DIRECTIONS)", "sideways")

    # U-05: source_ref=main_constants drift → RegistryError, loader refuses to load.
    def test_u05_enum_drift_rejected_by_loader(self):
        for enum_name in ("SOURCE_TYPES", "STATUS"):
            bad = copy.deepcopy(self.reg)
            bad["enums"][enum_name]["values"] = bad["enums"][enum_name]["values"] + ["__drift__"]
            with self.assertRaises(pm.RegistryError):
                pm._validate(bad)

    # U-09: 409 has no force/overwrite escape hatch in the CLI source surface.
    def test_u09_no_force_overwrite_cli_flags(self):
        import tools.promote_staging_to_formal as psf
        with open(psf.__file__, encoding="utf-8") as fh:
            src = fh.read().lower()
        for token in ("--force", "--overwrite", "--force-conflict", "--ignore-conflict"):
            self.assertNotIn(token, src)


if __name__ == "__main__":
    unittest.main()
