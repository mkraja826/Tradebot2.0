import unittest
from btc_v2_research.context_scoring import macro_score,liquidation_score

class ContextTests(unittest.TestCase):
    def row(self,**kwargs):
        return dict(event_time=90,available_at=95,coverage_verified=True,**kwargs)
    def test_macro_direction(self):
        self.assertEqual(macro_score(self.row(dollar_change_pct=-1,real_yield_change_pp=-.25),100),1)
        self.assertEqual(macro_score(self.row(dollar_change_pct=1,real_yield_change_pp=.25),100),-1)
    def test_liquidation_direction(self):
        self.assertEqual(liquidation_score(self.row(forced_buy_notional=3,forced_sell_notional=1),100),.5)
    def test_future(self):
        self.assertIsNone(macro_score(self.row(dollar_change_pct=1,real_yield_change_pp=.25),94))
    def test_stale(self):
        self.assertIsNone(liquidation_score(self.row(forced_buy_notional=3,forced_sell_notional=1),151))
    def test_unverified(self):
        r=self.row(forced_buy_notional=3,forced_sell_notional=1)
        r["coverage_verified"]=False
        self.assertIsNone(liquidation_score(r,100))
    def test_missing_or_invalid(self):
        self.assertIsNone(macro_score(None,100))
        self.assertIsNone(liquidation_score(self.row(forced_buy_notional=-1,forced_sell_notional=1),100))
        self.assertIsNone(liquidation_score(self.row(forced_buy_notional=0,forced_sell_notional=0),100))
