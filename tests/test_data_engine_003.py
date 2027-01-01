import unittest

from backend.app.services.lossless_json import loads


class LosslessDecimalBoundaryTests(unittest.TestCase):
    def test_rejects_decimal_literals_that_float_would_change(self):
        for literal in ("0.1234567890123456789", "12345.000000000000001"):
            with self.assertRaisesRegex(ValueError, "loses precision"):
                loads('{"value":' + literal + '}')

    def test_keeps_short_decimal_literals(self):
        self.assertEqual(loads('{"value":0.1}')["value"], 0.1)


if __name__ == "__main__":
    unittest.main()
