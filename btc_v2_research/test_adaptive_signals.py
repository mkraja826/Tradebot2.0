import unittest
from btc_v2_research.adaptive_signals import produce, shadow_decision

class AdaptiveSignalsTests(unittest.TestCase):
    def setUp(self):
        self.asof=6600
        self.bars=[dict(time=i*300,open=100,high=101,low=99,close=100) for i in range(22)]
        self.ctx=dict(status="observed",asof=self.asof,atr=2,hour_trend=1,
                      regime=dict(trend="bullish",volatility="normal"),
                      checks=dict(ema9_15m=100,ema21_15m=98,prior_high=108,prior_low=92))
        self.weighted=dict(asof=self.asof,features=dict(structure=1,flow=1,depth=.8,open_interest=1))
    def last(self,o,h,l,c):
        self.bars[-1].update(open=o,high=h,low=l,close=c)
    def test_pullback_long_and_momentum(self):
        self.last(100,102,99,101)
        r=produce(self.bars,self.ctx,self.weighted)
        self.assertEqual(r["candidates"]["ema_pullback"],1)
        self.assertEqual(r["candidates"]["flow_momentum"],1)
        self.assertFalse(r["execution_eligible"])
    def test_short_symmetry(self):
        self.ctx.update(hour_trend=-1)
        self.ctx["checks"].update(ema9_15m=100,ema21_15m=102)
        self.weighted["features"].update(flow=-1,depth=-.8)
        self.last(100,101,98,99)
        r=produce(self.bars,self.ctx,self.weighted)["candidates"]
        self.assertEqual(r["ema_pullback"],-1)
        self.assertEqual(r["flow_momentum"],-1)
    def test_range_long(self):
        self.ctx["regime"]["trend"]="range_or_weak"
        self.ctx["checks"].update(prior_low=99,prior_high=108)
        self.last(100,102,99,101)
        self.assertEqual(produce(self.bars,self.ctx,self.weighted)["candidates"]["range_reversion"],1)
    def test_missing_flow_depth(self):
        self.last(100,102,99,101)
        self.weighted["features"].pop("depth")
        self.assertEqual(produce(self.bars,self.ctx,self.weighted)["candidates"]["flow_momentum"],0)
    def test_incomplete_candle_ignored(self):
        expected=produce(self.bars,self.ctx,self.weighted)
        self.bars.append(dict(time=self.asof,open=100,high=500,low=1,close=499))
        self.assertEqual(produce(self.bars,self.ctx,self.weighted),expected)
    def test_gap_and_bad_price_rejected(self):
        self.bars.pop(8)
        self.assertEqual(produce(self.bars,self.ctx,self.weighted)["reason"],"invalid_or_stale_input")
        self.setUp(); self.bars[-1]["high"]=float("nan")
        self.assertEqual(produce(self.bars,self.ctx,self.weighted)["reason"],"invalid_or_stale_input")
    def test_mismatched_observation(self):
        self.weighted["asof"]-=1
        self.assertEqual(produce(self.bars,self.ctx,self.weighted)["reason"],"invalid_or_stale_input")
    def test_shadow_combination_no_execution(self):
        self.last(100,102,99,101)
        r=shadow_decision(self.bars,dict(context=self.ctx,weighted=self.weighted))
        self.assertEqual(r["decision"]["strategy"],"ema_pullback")
        self.assertFalse(r["execution_eligible"])
        self.assertFalse(r["decision"]["execution_eligible"])
