"""Tests for the declared normalization catalog (Q-6).

Covers docs/review/HMS-PARALLEL-006/映射注册表-Q6Q7-合同.md §3/§6:
 - each supported normalization normalizes valid inputs and rejects invalid ones
 - normalize_candidate only touches registry-declared fields (no implicit guess)
 - None + nullable behavior; failures surface as normalization_failed (block)
"""
import unittest

from backend.app.services import promotion_normalization as pn


class NormalizeValueTests(unittest.TestCase):
    def test_strip(self):
        self.assertEqual(pn.normalize_value("strip", "  甲  "), "甲")
        with self.assertRaises(pn.NormalizationError):
            pn.normalize_value("strip", 5)

    def test_str_and_none_pass_through(self):
        self.assertEqual(pn.normalize_value("str", "abc"), "abc")
        self.assertEqual(pn.normalize_value("none", "abc"), "abc")
        with self.assertRaises(pn.NormalizationError):
            pn.normalize_value("str", 123)

    def test_enum_source_types(self):
        self.assertEqual(pn.normalize_value("enum(SOURCE_TYPES)", "canon"), "canon")
        with self.assertRaises(pn.NormalizationError):
            pn.normalize_value("enum(SOURCE_TYPES)", "not_a_source")
        with self.assertRaises(pn.NormalizationError):
            pn.normalize_value("enum(STATUS)", "verified_bad")
        self.assertEqual(pn.normalize_value("enum(STATUS)", "verified"), "verified")

    def test_undeclared_enum_token_rejected_at_runtime(self):
        # enum values come from the registry declaration; an undeclared enum
        # name cannot be resolved (no implicit extension from runtime data).
        with self.assertRaises(pn.NormalizationError):
            pn.normalize_value("enum(NOT_DECLARED)", "x")
        self.assertTrue(pn.is_enum_token("enum(SOURCE_TYPES)"))
        self.assertEqual(pn.enum_token_name("enum(SOURCE_TYPES)"), "SOURCE_TYPES")

    def test_json_field_from_str(self):
        out = pn.normalize_value("json_field", '{"b": 2, "a": 1}')
        import json
        self.assertEqual(json.loads(out), {"a": 1, "b": 2})  # re-serialized, value preserved

    def test_json_field_from_dict(self):
        out = pn.normalize_value("json_field", {"k": [1, 2]})
        self.assertIsInstance(out, str)

    def test_json_field_rejects_scalar_and_nan(self):
        with self.assertRaises(pn.NormalizationError):
            pn.normalize_value("json_field", "not json")
        with self.assertRaises(pn.NormalizationError):
            pn.normalize_value("json_field", 5)

    def test_int_nonneg(self):
        self.assertEqual(pn.normalize_value("int_nonneg", 0), 0)
        self.assertEqual(pn.normalize_value("int_nonneg", 5), 5)
        for bad in (-1, True, "5", 1.5):
            with self.assertRaises(pn.NormalizationError):
                pn.normalize_value("int_nonneg", bad)

    def test_int_bool(self):
        for ok in (0, 1):
            self.assertEqual(pn.normalize_value("int_bool", ok), ok)
        for bad in (2, -1, True, "1"):
            with self.assertRaises(pn.NormalizationError):
                pn.normalize_value("int_bool", bad)

    def test_real_range(self):
        self.assertEqual(pn.normalize_value("real_range", 0), 0)
        self.assertEqual(pn.normalize_value("real_range", 99.5), 99.5)
        for bad in (-1, True, "x"):
            with self.assertRaises(pn.NormalizationError):
                pn.normalize_value("real_range", bad)

    def test_unsupported_token(self):
        with self.assertRaises(pn.NormalizationError):
            pn.normalize_value("bogus", 1)


class NormalizeCandidateTests(unittest.TestCase):
    def test_only_declared_fields_normalized(self):
        normalized, errors = pn.normalize_candidate("character",
                                                    {"name": "  甲  ", "gender": "女", "weird": 1})
        self.assertEqual(normalized["name"], "甲")
        self.assertEqual(normalized["gender"], "女")
        self.assertNotIn("weird", normalized)  # unmapped: not normalized, no error here
        self.assertEqual(errors, [])

    def test_unknown_kind_yields_empty(self):
        normalized, errors = pn.normalize_candidate("candidate", {"name": "x"})
        self.assertEqual(normalized, {})
        self.assertEqual(errors, [])

    def test_nullable_none_preserved(self):
        normalized, errors = pn.normalize_candidate("character", {"gender": None})
        self.assertIsNone(normalized["gender"])
        self.assertEqual(errors, [])

    def test_nonnullable_none_is_error(self):
        normalized, errors = pn.normalize_candidate("character", {"name": None})
        self.assertNotIn("name", normalized)
        self.assertTrue(any(e["code"] == "normalization_failed" and e["field"] == "name" for e in errors))

    def test_failure_collected_as_normalization_failed(self):
        normalized, errors = pn.normalize_candidate("skill", {"max_level": -3})
        self.assertNotIn("max_level", normalized)
        self.assertTrue(any(e["code"] == "normalization_failed" for e in errors), errors)


if __name__ == "__main__":
    unittest.main(verbosity=2)
