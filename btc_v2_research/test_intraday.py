import unittest
from btc_v2_research.intraday_history import validate
from btc_v2_research.intraday_risk import bracket
from btc_v2_research.intraday_signals import completed,signal,ema
from btc_v2_research.intraday_replay import simulate

def row(t,p=100):
    return dict(time=t,open=p,high=p+1,low=p-1,close=p,volume=1)

class IntradayTests(unittest.TestCase):
    def test_history(self):
        self.assertEqual(validate([row(300),row(0)],0,600,300),[row(0),row(300)])
    def test_missing(self):
        with self.assertRaises(ValueError):
            validate([row(0)],0,600,300)
    def test_duplicate(self):
        with self.assertRaises(ValueError):
            validate([row(0),row(0)],0,300,300)
    def test_invalid_ohlc(self):
        with self.assertRaises(ValueError):
            validate([{**row(0),"high":90}],0,300,300)
    def test_completed(self):
        self.assertEqual(completed([row(0),row(300)],300,599),[row(0)])
    def test_ema(self):
        self.assertEqual(ema([1,2,3],3),2)
    def test_risk(self):
        for side in (-1,1):
            r=bracket(100,side,1)
            self.assertTrue(r["research_eligible"])
            self.assertFalse(r["execution_eligible"])
            self.assertGreater(side*(r["stop"]-r["modeled_liquidation"]),0)
            self.assertFalse(bracket(100,side,5)["research_eligible"])
    def test_prefix(self):
        t=60*3600
        a,b,c=([row(i) for i in range(0,t,step)] for step in (300,900,3600))
        before=signal(a,b,c,t)
        self.assertEqual(before,signal(a+[row(t,200)],b+[row(t,200)],c+[row(t,200)],t))
        self.assertEqual(before["status"],"observed")
    def test_flat_replay(self):
        t=60*3600
        a,b,c=([row(i) for i in range(0,t+3600,step)] for step in (300,900,3600))
        r,trades=simulate(a,b,c,a,"continuation",t,t+3600)
        self.assertEqual(r["return_pct"],0)
        self.assertEqual(trades,[])
