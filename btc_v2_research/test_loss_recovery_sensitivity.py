import unittest
from decimal import Decimal
from btc_v2_research.loss_recovery_sensitivity import compare

class SensitivityTests(unittest.TestCase):
    def test_no_lookahead_and_two_win_restoration(self):
        trades=[dict(opened=2*i,closed=2*i+1,quantity=20,net_before_funding=p)
                for i,p in enumerate([-10,20,20,-10,-10,20])]
        result=compare(trades)
        self.assertEqual([r["scenario_quantity"] for r in result["trades"]],[20,15,15,20,15,10])
        self.assertEqual(result["status"],"outcome_only_sensitivity")
        self.assertEqual(Decimal(result["scenario_pnl"]),Decimal("12.5"))
    def test_unordered_or_overlapping_rejected(self):
        with self.assertRaises(ValueError):
            compare([dict(opened=1,closed=3,quantity=5,net_before_funding=-5),
                     dict(opened=2,closed=4,quantity=5,net_before_funding=5)])
    def test_zero_size_does_not_restore_risk(self):
        result=compare([dict(opened=2*i,closed=2*i+1,quantity=q,net_before_funding=p)
                       for i,(q,p) in enumerate([(4,-10),(1,10),(1,10),(4,10)])])
        self.assertEqual([r["scenario_quantity"] for r in result["trades"]],[4,0,0,3])

if __name__=="__main__":
    unittest.main()
