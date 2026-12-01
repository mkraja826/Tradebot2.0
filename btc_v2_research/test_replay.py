import unittest
from datetime import date,timedelta
from btc_v2_research.technicals import Bar,features,smooth,vwap,disagreement
from btc_v2_research.replay import Costs,simulate,summarize
from btc_v2_research.validation import bootstrap

class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.bars=[Bar(date(2020,1,1)+timedelta(i),100+i,101+i,99+i,100+i,1) for i in range(202)]
        self.f=features(self.bars)
    def test_wilder_and_ema(self):
        self.assertEqual(smooth([1,2,3,4],3,.5),[None,None,2,3])
        r=self.f[-1]
        self.assertEqual((r["atr"],r["adx"],r["rsi"]),(2,100,100))
        for n in (9,21,50,200):
            self.assertAlmostEqual(r[f"ema{n}"],301-(n-1)/2)
        self.assertAlmostEqual(r["vwap20_proxy"],291.5)
        self.assertEqual(sum(r["volume_profile"].values()),20)
        self.assertTrue(disagreement(1,-2))
        self.assertIsNone(disagreement(1,None))
    def test_inputs_and_prefix(self):
        with self.assertRaises(ValueError): features(self.bars[:80]+self.bars[81:])
        self.assertEqual(self.f[:201],features(self.bars[:201]))
        self.assertIsNone(self.f[198])
    def test_vwap_missing(self):
        self.assertIsNone(vwap([Bar(date.today(),1,1,1,1,0)]))
    def test_collision_mark_and_fee(self):
        self.bars[200]=Bar(self.bars[200].day,300,320,270,301,1)
        marks={b.day:vars(b) for b in self.bars}
        rates=dict.fromkeys(marks,0.)
        for conservative,reason in ((True,"liquidation"),(False,"stop")):
            kwargs=dict(mode="ema",cost=Costs(liquidation_first=conservative))
            _,_,trades=simulate(self.bars,self.f,marks,rates,200,200,**kwargs)
            self.assertEqual(trades[0]["exit"],reason)
            self.assertLess(trades[0]["net"],0)
    def test_summary(self):
        r=summarize([1,1.2,.9],[{"before":1,"net":.2,"exit":"target"},{"before":1.2,"net":-.3,"exit":"stop"}])
        self.assertAlmostEqual(r["drawdown_pct"],25)
        self.assertAlmostEqual(r["profit_factor"],2/3)
        self.assertEqual(bootstrap([1,1.1,.9],runs=100),bootstrap([1,1.1,.9],runs=100))
