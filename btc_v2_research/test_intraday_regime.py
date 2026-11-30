import unittest
from btc_v2_research.intraday_regime import regime
from btc_v2_research.intraday_regime_report import report

class RegimeTests(unittest.TestCase):
    def test_warmup(self):
        self.assertEqual(regime([])["status"],"warmup")
    def test_direction(self):
        for side,expected in [(1,"bullish"),(-1,"bearish")]:
            rows=[dict(close=200+side*i,high=201+side*i,low=199+side*i) for i in range(85)]
            r=regime(rows)
            self.assertEqual(r["trend"],expected)
            self.assertAlmostEqual(r["adx"],100)
            self.assertEqual(r["volatility"],"normal")
    def test_flat(self):
        r=regime([dict(close=100,high=100,low=100)]*85)
        self.assertEqual(r["trend"],"range_or_weak")
        self.assertEqual(r["volatility"],"unknown")
    def test_report(self):
        t=dict(net=-.02,before=1.,entry_fee=.001,exit_fee=.001,funding_payment=-.001,entry_slippage=.001,exit_slippage=.001,exit="stop",side=1,entry_context={"regime":{"trend":"bullish","volatility":"normal"}})
        r=report({"input_sha256":{},"results":{"continuation":{"trades":[t]}}})["results"]["continuation"]
        self.assertAlmostEqual(r["all"]["mean_modeled_cost_pct"],.5)
        self.assertAlmostEqual(r["alignment:aligned"]["expectancy_pct"],-2)
        self.assertTrue(r["all"]["small_sample"])
        self.assertEqual(r["all"]["liquidations"],0)
