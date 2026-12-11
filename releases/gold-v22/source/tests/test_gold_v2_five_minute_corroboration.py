import unittest
from recover_trading.gold_v2_engine import Bar
from recover_trading.gold_v2_mark_model import corroborate_five_minute,evaluate_mark
NOW=3600000
def frame(sec):
    return [Bar(t,100,101,99,100,0) for t in range(NOW-249*sec,NOW+1,sec)]
def sample():
    b=frame(300);t=b[140].ts;b[140]=Bar(t,100,130,99,100,0)
    f=[Bar(x,100,101,99,100,0) for x in range(t-240,t+1,60)]
    f[2]=Bar(t-120,100,130,99,100,0)
    return b,t,f
class FiveMinuteTests(unittest.TestCase):
    def test_valid(self):
        b,t,f=sample()
        self.assertEqual(corroborate_five_minute(b,b,{t:(f,f)},NOW)["status"],"historical_volatility_corroborated")
    def test_missing(self):
        b,t,f=sample()
        self.assertEqual(corroborate_five_minute(b,b,{},NOW)["status"],"historical_extreme_range_unverified")
    def test_gap(self):
        b,t,f=sample()
        self.assertEqual(corroborate_five_minute(b,b,{t:(f[:-1],f)},NOW)["status"],"historical_extreme_range_unverified")
    def test_invalid(self):
        b,t,f=sample();bad=list(f);bad[1]=Bar(f[1].ts,100,98,99,100,0)
        self.assertEqual(corroborate_five_minute(b,b,{t:(bad,f)},NOW)["status"],"historical_extreme_range_unverified")
    def test_mismatch(self):
        b,t,f=sample();bad=list(f);bad[2]=Bar(f[2].ts,100,129,99,100,0)
        self.assertEqual(corroborate_five_minute(b,b,{t:(f,bad)},NOW)["status"],"historical_extreme_range_unverified")
    def test_peer(self):
        b,t,f=sample()
        self.assertEqual(corroborate_five_minute(b,frame(300),{t:(f,f)},NOW)["status"],"historical_extreme_range_unverified")
    def test_current_shock(self):
        b,t,f=sample();b[-1]=Bar(NOW,100,130,99,100,0)
        self.assertEqual(corroborate_five_minute(b,b,{t:(f,f)},NOW)["status"],"current_true_range_unverified")
    def test_stale(self):
        b,t,f=sample()
        self.assertEqual(corroborate_five_minute(b,b,{t:(f,f)},NOW+300)["status"],"stale")
    def test_evaluation(self):
        b,t,f=sample()
        x=evaluate_mark({300:b,900:frame(900),3600:frame(3600)},{300:b},[],NOW,five_minute_evidence={t:(f,f)})
        self.assertEqual(x["status"],"observed")
        self.assertFalse(x["execution_eligible"])
