import unittest
from clean_gold.protection import verify_protection


class ProtectionTests(unittest.TestCase):

    def test_long(self):
        self.assertTrue(verify_protection(
            "buy", 3500, 3490, 3530, 0.01
        )["valid"])

    def test_short(self):
        self.assertTrue(verify_protection(
            "sell", 3500, 3510, 3470, 0.01
        )["valid"])

    def test_wrong_ratio(self):
        self.assertFalse(verify_protection(
            "buy", 3500, 3490, 3520, 0.01
        )["valid"])

    def test_wrong_stop_direction(self):
        self.assertFalse(verify_protection(
            "buy", 3500, 3510, 3530, 0.01
        )["valid"])

    def test_invalid_price(self):
        with self.assertRaises(ValueError):
            verify_protection(
                "buy", 0, 3490, 3530, 0.01
            )


if __name__ == "__main__":
    unittest.main()
