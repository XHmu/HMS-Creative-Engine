"""Tests for U-01 v1 structure normalization (aliases/sources/provenance/relations).

Covers docs/review/HMS-PARALLEL-012/canon-structure-aliases-sources-provenance-relations-v1.md:
legal structures normalize to insertable rows; illegal structures produce
``structure_invalid`` errors (blocked); blank alias filtering + dedup mirror
``main.apply()``; FK existence resolved via an injected resolver.
"""
import unittest

from backend.app.services import promotion_normalization as pn


def _resolve(existing_by_table):
    def resolver(table, ids):
        return set(existing_by_table.get(table, []))
    return resolver


class StructureNormalizationTests(unittest.TestCase):
    def test_aliases_strip_dedup_filter_blank(self):
        cand = {"aliases": [" 甲 ", "", "乙", "甲", "  "]}
        rows, errs = pn.normalize_structures("character", cand)
        self.assertEqual(errs, [])
        self.assertEqual(rows["aliases"], [{"alias": "甲"}, {"alias": "乙"}])

    def test_aliases_non_list_or_non_str_blocked(self):
        rows, errs = pn.normalize_structures("character", {"aliases": "x"})
        self.assertTrue(any(e["code"] == "structure_invalid" for e in errs))
        rows, errs = pn.normalize_structures("character", {"aliases": [1, "ok"]})
        self.assertTrue(any("必须为字符串" in e["message"] for e in errs))

    def test_sources_valid_with_defaults(self):
        resolver = _resolve({"source_references": ["s1"]})
        cand = {"sources": [{"source_id": "s1"}]}
        rows, errs = pn.normalize_structures("character", cand, resolve_refs=resolver)
        self.assertEqual(errs, [])
        self.assertEqual(rows["sources"], [
            {"source_id": "s1", "evidence_type": "explicit", "confidence": None, "notes": None}])

    def test_sources_missing_source_id_blocked(self):
        rows, errs = pn.normalize_structures("character", {"sources": [{"x": 1}]})
        self.assertTrue(any(e["field"] in ("source_id", None) and e["code"] == "structure_invalid"
                            for e in errs))

    def test_sources_evidence_type_enum_and_confidence_range(self):
        resolver = _resolve({"source_references": ["s1"]})
        rows, errs = pn.normalize_structures(
            "character", {"sources": [{"source_id": "s1", "evidence_type": "bad"}]},
            resolve_refs=resolver)
        self.assertTrue(any("EVIDENCE_TYPES" in e["message"] or "枚举" in e["message"]
                            for e in errs))
        rows, errs = pn.normalize_structures(
            "character", {"sources": [{"source_id": "s1", "confidence": 2}]},
            resolve_refs=resolver)
        self.assertTrue(any("[0, 1]" in e["message"] for e in errs))
        rows, errs = pn.normalize_structures(
            "character", {"sources": [{"source_id": "s1", "confidence": 1.0}]},
            resolve_refs=resolver)
        self.assertEqual(errs, [])

    def test_sources_duplicate_source_id_blocked(self):
        resolver = _resolve({"source_references": ["s1", "s2"]})
        cand = {"sources": [{"source_id": "s1"}, {"source_id": "s1"}]}
        rows, errs = pn.normalize_structures("character", cand, resolve_refs=resolver)
        self.assertTrue(any("重复唯一键" in e["message"] for e in errs))

    def test_sources_fk_missing_blocked(self):
        resolver = _resolve({"source_references": []})
        rows, errs = pn.normalize_structures(
            "character", {"sources": [{"source_id": "ghost"}]}, resolve_refs=resolver)
        self.assertTrue(any("引用不存在" in e["message"] for e in errs))

    def test_sources_extra_key_blocked(self):
        resolver = _resolve({"source_references": ["s1"]})
        rows, errs = pn.normalize_structures(
            "character", {"sources": [{"source_id": "s1", "extra": 1}]},
            resolve_refs=resolver)
        self.assertTrue(any("未声明字段" in e["message"] for e in errs))

    def test_provenance_valid(self):
        resolver = _resolve({"source_references": ["s1"]})
        cand = {"provenance": [{"field_path": "  name  ", "source_id": "s1"}]}
        rows, errs = pn.normalize_structures("character", cand, resolve_refs=resolver)
        self.assertEqual(errs, [])
        self.assertEqual(rows["provenance"], [
            {"field_path": "name", "source_id": "s1", "evidence_type": "explicit", "notes": None}])

    def test_provenance_empty_field_path_blocked(self):
        resolver = _resolve({"source_references": ["s1"]})
        rows, errs = pn.normalize_structures(
            "character", {"provenance": [{"field_path": "   ", "source_id": "s1"}]},
            resolve_refs=resolver)
        self.assertTrue(any("不能为空" in e["message"] for e in errs))

    def test_relations_valid_metadata_json(self):
        resolver = _resolve({"entities": ["e1", "e2"]})
        cand = {"relations": [{"target_entity_id": "e2", "relation_type": "朋友",
                               "metadata": {"k": 1}}]}
        rows, errs = pn.normalize_structures("character", cand, target_id="e1",
                                             resolve_refs=resolver)
        self.assertEqual(errs, [])
        self.assertEqual(rows["relations"][0]["direction"], "directed")
        import json
        self.assertEqual(json.loads(rows["relations"][0]["metadata"]), {"k": 1})

    def test_relations_self_ref_blocked(self):
        resolver = _resolve({"entities": ["e1"]})
        cand = {"relations": [{"target_entity_id": "e1", "relation_type": "x"}]}
        rows, errs = pn.normalize_structures("character", cand, target_id="e1",
                                             resolve_refs=resolver)
        self.assertTrue(any("自身" in e["message"] for e in errs))

    def test_relations_missing_target_blocked(self):
        resolver = _resolve({"entities": ["e1", "ghost"]})
        cand = {"relations": [{"target_entity_id": "ghost", "relation_type": "x"}]}
        rows, errs = pn.normalize_structures("character", cand, target_id="e1",
                                             resolve_refs=resolver)
        self.assertEqual(errs, [])  # ghost exists in resolver → OK
        resolver2 = _resolve({"entities": ["e1"]})
        rows, errs = pn.normalize_structures("character", cand, target_id="e1",
                                             resolve_refs=resolver2)
        self.assertTrue(any("引用不存在" in e["message"] for e in errs))

    def test_relations_bad_metadata_blocked(self):
        resolver = _resolve({"entities": ["e1", "e2"]})
        cand = {"relations": [{"target_entity_id": "e2", "relation_type": "x", "metadata": "{bad"}]}
        rows, errs = pn.normalize_structures("character", cand, target_id="e1",
                                             resolve_refs=resolver)
        self.assertTrue(any("JSON" in e["message"] for e in errs))

    def test_relations_bad_direction_blocked(self):
        resolver = _resolve({"entities": ["e1", "e2"]})
        cand = {"relations": [{"target_entity_id": "e2", "relation_type": "x", "direction": "sideways"}]}
        rows, errs = pn.normalize_structures("character", cand, target_id="e1",
                                             resolve_refs=resolver)
        self.assertTrue(any(e["code"] == "structure_invalid" for e in errs))

    def test_no_resolver_degrades_fk_check(self):
        # Without a resolver, FK existence is not checked (format-only); other
        # errors still surface. This matches spec §6/§10.4 degraded dry-run.
        cand = {"sources": [{"source_id": "ghost"}],
                "provenance": [{"field_path": "", "source_id": "s1"}]}
        rows, errs = pn.normalize_structures("character", cand)
        self.assertFalse(any("引用不存在" in e["message"] for e in errs))
        self.assertTrue(any("不能为空" in e["message"] for e in errs))

    def test_structures_absent_are_not_errors(self):
        rows, errs = pn.normalize_structures("character", {"name": "x"})
        self.assertEqual(rows, {})
        self.assertEqual(errs, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
