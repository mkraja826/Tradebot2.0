import unittest
from decimal import Decimal as D
from offline_replay import Signal, Quote, replay

A = "mark_trend_pullback"
B = "mark_volatility_expansion"

def q(ts,bid,ask): return Quote(ts,D(bid),D(ask))
def run(signals,quotes,**kw):
    options = dict(start=0,end=1200,horizon=300,max_lag=10,fee_bps=D(0),
                   slippage_bps=D(0),funding_cost_bps=D(0),inputs_verified=True)
    return replay(signals,quotes,**(options|kw))

class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.s = Signal(A,"LONG",300)
        self.q = [q(300,"1","1"),q(301,"99","100"),q(601,"101","102")]
    def test_provenance(self):
        self.assertEqual(run([self.s],self.q,inputs_verified=False)["status"],"input_provenance_unverified")
    def test_strictly_after_signal(self):
        r = run([self.s],self.q)["observations"][0]
        self.assertEqual((r["entry_ts"],r["exit_ts"],D(r["net_return_bps"])),(301,601,D(100)))
    def test_short_crosses_spread(self):
        r=run([Signal(A,"SHORT",300)],[q(301,"100","101"),q(601,"98","99")])["observations"][0]
        self.assertEqual(D(r["net_return_bps"]),D(100))
    def test_costs(self):
        r=run([self.s],self.q,fee_bps=D(10),funding_cost_bps=D(2))["observations"][0]
        self.assertEqual(D(r["net_return_bps"]),D("77.9"))
        s=run([self.s],self.q,slippage_bps=D(10))["observations"][0]
        self.assertLess(D(s["net_return_bps"]),D(100))
    def test_missing_entry(self):
        self.assertEqual(run([self.s],[self.q[-1]])["observations"][0]["status"],"entry_quote_missing")
    def test_missing_exit(self):
        self.assertEqual(run([self.s],self.q[:2])["observations"][0]["status"],"exit_quote_missing")
    def test_no_split_leak(self):
        self.assertEqual(run([self.s],self.q,end=601)["observations"][0]["status"],"exit_quote_missing")
    def test_duplicate_and_family_isolation(self):
        r=run([self.s,self.s,Signal(B,"LONG",300)],self.q)
        self.assertEqual(len(r["observations"]),2)
        self.assertEqual(r["execution_effect"],"none")
    def test_conflict(self):
        r=run([self.s,Signal(A,"SHORT",300)],self.q)["observations"][0]
        self.assertEqual(r["status"],"conflicting_direction")
        self.assertIsNone(r["net_return_bps"])
    def test_invalid_quotes(self):
        for quotes in (self.q[::-1],self.q+[self.q[-1]],[q(301,"101","100")]):
            with self.subTest(quotes=quotes), self.assertRaises(ValueError):
                run([self.s],quotes)
    def test_excluded_family(self):
        with self.assertRaises(ValueError): run([Signal("mark_rsi_reversal","LONG",300)],self.q)

if __name__=="__main__": unittest.main()
