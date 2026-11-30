import unittest
from btc_v2_research.flow_alignment import AsOf
from btc_v2_research.weighted_features import evaluate
from btc_v2_research.regime_selector import select
from btc_v2_research.weighted_qa import WeightedQA

class IntegrationTests(unittest.TestCase):
    def decision(self,side=1,available=100):
        ctx=dict(status="observed",asof=100,hour_trend=side,checks=dict(ema9_15m=100+side,ema21_15m=100),regime=dict(trend="bullish" if side==1 else "bearish",volatility="normal"),candidates=dict(continuation=side))
        indexes=[AsOf([dict(available_at=available,**v)]) for v in (dict(delta_ratio=.3*side),dict(change_pct=.5),dict(funding_rate=-.001*side),dict(imbalance=.2*side))]
        return select(ctx,evaluate(ctx,100,*indexes))
    def test_symmetric_selection(self):
        for side in (1,-1):
            d=self.decision(side)
            self.assertEqual(d["side"],side)
            self.assertEqual(d["strategy"],"continuation")
            self.assertEqual(d["weighted"]["coverage"],80)
            self.assertFalse(d["execution_eligible"])
    def test_future_data_excluded(self):
        d=self.decision(available=101)
        self.assertEqual(d["side"],0)
        self.assertEqual(d["weighted"]["coverage"],25)
    def test_qa(self):
        q=WeightedQA()
        for d in (self.decision(),self.decision(-1),self.decision(available=101)):
            q.record(d)
        r=q.report()
        self.assertEqual(r["counts"]["evaluations"],3)
        self.assertEqual(r["counts"]["long"],1)
        self.assertEqual(r["counts"]["short"],1)
        self.assertEqual(r["counts"]["no_entry"],1)
        self.assertEqual(r["counts"]["macro:unavailable"],3)
        self.assertAlmostEqual(r["mean_scores"]["coverage"],185/3)
    def test_regime_restriction(self):
        ctx=dict(status="observed",regime=dict(trend="range_or_weak",volatility="normal"),candidates=dict(continuation=1))
        self.assertEqual(select(ctx,dict(side=1))["side"],0)
