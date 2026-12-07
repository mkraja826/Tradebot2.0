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

class AsymmetricBaselineTests(unittest.TestCase):
    def test_peer_below_anomaly_threshold_but_exact_and_similar(self):
        from recover_trading.gold_v2_feed_diagnostics import anomalies
        b,t,f=sample()
        peer=[Bar(v.ts,100,102,98,100,0) for v in b]
        peer[140]=b[140]
        self.assertIn(t,[x["close_timestamp"] for x in anomalies(b)])
        self.assertNotIn(t,[x["close_timestamp"] for x in anomalies(peer)])
        x=corroborate_five_minute(b,peer,{t:(f,f)},NOW)
        self.assertEqual(x["status"],"historical_volatility_corroborated")
        self.assertEqual(x["corroborated"],[t])

    def test_peer_below_threshold_and_dissimilar_range_rejected(self):
        b,t,f=sample()
        peer=[Bar(v.ts,100,102,98,100,0) for v in b]
        peer[140]=Bar(t,100,110,99,100,0)
        fine=list(f);fine[2]=Bar(t-120,100,110,99,100,0)
        x=corroborate_five_minute(b,peer,{t:(f,fine)},NOW)
        self.assertEqual(x["status"],"historical_extreme_range_unverified")

    def test_peer_below_threshold_without_exact_proof_rejected(self):
        b,t,f=sample()
        peer=[Bar(v.ts,100,102,98,100,0) for v in b]
        peer[140]=b[140]
        x=corroborate_five_minute(b,peer,{t:(f,f[:-1])},NOW)
        self.assertEqual(x["status"],"historical_extreme_range_unverified")
