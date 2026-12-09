import unittest
from decimal import Decimal
from fractions import Fraction
from recover_trading.gold_v2_episode import weighted_price_matches,reconcile
from test_gold_v2_episode import fixture,NOW

class EntryPrecisionTests(unittest.TestCase):
    def test_real_repeating_average(self):
        total=Fraction(1615)*Fraction("3738.16")+Fraction(359)*Fraction("3738.14")
        self.assertTrue(weighted_price_matches(total,Decimal(1974),Decimal("3738.156362715298885512")))
        self.assertFalse(weighted_price_matches(total,Decimal(1974),Decimal("3738.156362715298885513")))
    def test_exact_value(self):
        self.assertTrue(weighted_price_matches(Fraction(400),Decimal(4),Decimal("100")))
    def test_coarse_rounding_not_accepted(self):
        self.assertFalse(weighted_price_matches(Fraction("300.01"),Decimal(3),Decimal("100.003")))
    def test_snapshot_still_matches_receipt_exactly(self):
        a=fixture()
        a[4]["positions"][0]["entry_price"]="100.000000000000000001"
        self.assertEqual(reconcile(*a,now=NOW,complete=True)["status"],"entry_price_unverified")
    def test_split_entry_rounding_full_replay(self):
        a=fixture()
        a[2][0]["price"]="100.000000000000000001"
        a[1]["average_fill_price"]="100.000000000000000000"
        a[4]["positions"][0]["entry_price"]="100.000000000000000000"
        self.assertEqual(reconcile(*a,now=NOW,complete=True)["status"],"owned_open")
