import unittest
from btc_v2_research.flow_alignment import AsOf
from btc_v2_research.flow_experiment import evaluate

class HistoricalConfirmationTests(unittest.TestCase):
    def decision(self,book_time,imbalance=.2):
        t=300
        return evaluate({"candidates":{"breakout_retest":1}},t,
            AsOf([{"available_at":300,"delta_ratio":.2}]),
            AsOf([{"available_at":295,"change_pct":1}]),
            AsOf([{"available_at":100,"funding_rate":0}]),
            AsOf([{"available_at":book_time,"imbalance":imbalance}]))
    def test_historical_snapshot(self):
        self.assertEqual(self.decision(276)["side"],1)
    def test_stale(self):
        self.assertEqual(self.decision(264)["reason"],"book_unavailable")
    def test_future(self):
        self.assertEqual(self.decision(301)["reason"],"book_unavailable")
    def test_opposing_depth(self):
        r=self.decision(276,-.2)
        self.assertEqual(r["side"],0)
        self.assertFalse(r["checks"]["depth"])
    def test_never_execution(self):
        self.assertFalse(self.decision(276)["execution_eligible"])
