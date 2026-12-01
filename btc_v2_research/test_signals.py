from datetime import datetime,timezone
import unittest
from btc_v2_research import context_sources
from btc_v2_research.strategy import decide

class Signals(unittest.TestCase):
    def setUp(self):
        self.f=dict(adx=30,ema9=4,ema21=3,ema50=2,ema200=1,weekly_momentum=.1,
                    retest_up=True,retest_down=False,sweep_low=False,sweep_high=False,
                    rsi=50,regime="trend",atr=2,oi_divergence=None,cvd_divergence=None)
    def test_long_retest_and_false_break(self):
        self.assertEqual(decide(None,self.f)["side"],1)
        self.assertEqual(decide(None,{**self.f,"sweep_high":True})["side"],0)
    def test_short_and_trailing_inputs(self):
        self.f.update(ema9=1,ema21=2,ema50=3,ema200=4,retest_up=False,retest_down=True,weekly_momentum=-.1)
        r=decide(None,self.f)
        self.assertEqual((r["side"],r["stop_distance"],r["reward_multiple"]),(-1,3,2.5))
    def test_range_and_exclusions(self):
        self.f.update(regime="range",sweep_low=True,rsi=30)
        self.assertEqual(decide(None,self.f)["side"],1)
        for regime in ("high_volatility","transition"):
            self.assertEqual(decide(None,{**self.f,"regime":regime})["side"],0)
    def test_flow_excludes_unclosed_candle(self):
        raw='[[0,0,0,0,"100","8",86399999,0,0,"7"],[86400000,0,0,0,"105","10",172799999,0,0,"3"],[172800000,0,0,0,"500","100",259199999,0,0,"100"]]'
        r=context_sources.decode("aggressive_flow",raw,datetime.fromtimestamp(172800,timezone.utc))
        self.assertEqual(r["volume_delta_btc"],-4)
        self.assertTrue(r["cvd_divergence"])
