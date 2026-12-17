"""M01: bounded diagnostics, with no relaxation of required evidence."""
import unittest
from research.gold_v23 import broker_observation as bo

class SchemaDiagnosticTests(unittest.TestCase):
    def test_missing_known_field(self):
        try:
            bo.position_rows([{}], 777)
        except KeyError as exc:
            self.assertEqual(bo.missing_field_diagnostic(exc),
                {"missing_field": "product_id", "observation_stage": "position_rows"})
        else:
            self.fail("missing product identity must not be accepted")

    def test_unknown_key_redacted(self):
        self.assertEqual(bo.missing_field_diagnostic(KeyError("private-value")),
            {"missing_field": "unknown_schema_field", "observation_stage": "unknown"})

    def test_non_string_key_redacted(self):
        self.assertEqual(bo.missing_field_diagnostic(KeyError(12345))["missing_field"],
                         "unknown_schema_field")

    def test_other_error_unchanged(self):
        self.assertEqual(bo.missing_field_diagnostic(ValueError("private")), {})

    def test_confirmed_flat_shape_preserved(self):
        self.assertEqual(bo.position_rows({"size":0,"entry_price":None},777), [])

    def test_missing_identity_not_fabricated(self):
        with self.assertRaises(KeyError):
            bo.position_rows({"size":1,"entry_price":"100"},777)
