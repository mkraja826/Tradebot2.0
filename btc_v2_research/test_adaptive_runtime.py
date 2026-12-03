import unittest
from btc_v2_research import test_demo_engine as f
from btc_v2_research.weighted_entry import WEIGHTS

class AdaptiveRuntimeTests(unittest.TestCase):
    setUp=f.EngineTests.setUp
    snapshot=f.EngineTests.snapshot
    def market(self,strength=.45):
        end=self.now//300*300
        five=[dict(time=end-(22-i)*300,open=60000,high=60100,low=59900,close=60000) for i in range(22)]
        return dict(five=five, context=dict(status="observed",asof=self.now,atr=300,hour_trend=1,
            regime=dict(trend="bullish",volatility="normal"),candidates=dict(continuation=1),
            checks=dict(ema9_15m=60000,ema21_15m=59900,prior_high=61000,prior_low=59000)),
            weighted=dict(asof=self.now,features=dict.fromkeys(WEIGHTS,strength)))
    def test_adaptive_candidate_sends_exact_simulated_size(self):
        import json
        first=self.engine.cycle(self.snapshot(),self.market())
        self.assertFalse(first["conditions"]["confirmation"])
        self.assertFalse(self.venue.calls)
        self.now+=15
        r=self.engine.cycle(self.snapshot(),self.market())
        self.assertEqual(r["status"],"confirmed")
        self.assertEqual(json.loads(self.venue.calls[0].data)["size"],16)
    def test_rejected_signal_does_not_send(self):
        r=self.engine.cycle(self.snapshot(),self.market(.1))
        self.assertFalse(r["conditions"]["score"])
        self.assertFalse(self.venue.calls)
        d=r['entry_diagnostics']
        self.assertEqual(d['checks']['confirmation']['status'],'not_evaluated')
        self.assertEqual(d['checks']['capital']['status'],'not_evaluated')
        self.assertEqual(d['sizing_reason'],'not_evaluated_no_selected_strategy')
    def test_confirmation_trace_tracks_valid_candidate(self):
        r=self.engine.cycle(self.snapshot(),self.market())
        d=r['entry_diagnostics']
        self.assertEqual(d['checks']['capital']['status'],'passed')
        self.assertEqual(d['checks']['confirmation']['status'],'failed')
        self.assertEqual(d['confirmation']['confirmation_reason'],'first_observation')
        self.assertEqual(d['sizing_reason'],'verified')
        self.assertFalse(self.venue.calls)
    def test_wrong_sizing_rejected(self):
        s=self.snapshot()
        s["sizing"]=dict(s["sizing_by_allocation"]["0.05"],quantity=17)
        with self.assertRaises(ValueError):
            self.engine.execute(s,event="wrong",action="entry",side="buy",size=17,stop="59000",target="62000")
        self.assertFalse(self.venue.calls)
