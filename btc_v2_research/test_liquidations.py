import unittest
import tempfile
from unittest.mock import patch
from types import SimpleNamespace
from btc_v2_research.liquidations import normalize
from btc_v2_research.liquidation_stream import RollingLiquidations
from btc_v2_research.liquidation_clusters import analyze
from btc_v2_research.liquidation_store import LiquidationStore

def event():
    return normalize({"topic":"allLiquidation.BTCUSDT","data":[{"s":"BTCUSDT","S":"Buy","T":1000000,"v":"2","p":"10050"}]})[0]

class LiquidationTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(event()["estimated_notional_usdt"],20100)
    def test_wrong_topic(self):
        self.assertEqual(normalize({"topic":"other"}),[])
    def test_cluster(self):
        row=analyze([event()],1001)
        self.assertEqual(row["clusters"][0]["price_lower"],10000)
        self.assertEqual(row["reported_side_imbalance"],1)
        self.assertIsNone(row["observed_intensity_ratio"])
    def test_duplicate_candidate(self):
        rolling=RollingLiquidations()
        rolling.add(event(),1001)
        rolling.add(event(),1001)
        self.assertEqual(rolling.summary(1001)["duplicate_candidates"],1)
    def test_old_event(self):
        self.assertFalse(RollingLiquidations().add(event(),1400))
    def test_storage(self):
        with tempfile.TemporaryDirectory() as root:
            store=LiquidationStore(root)
            try:
                with patch("btc_v2_research.liquidation_store.shutil.disk_usage",return_value=SimpleNamespace(free=1024**3)):
                    self.assertTrue(store.append({"status":"message_received"},1000))
                    self.assertFalse(store.append({"status":"message_received"},1001))
                    self.assertTrue(store.append({"status":"message_received"},1000000))
                    self.assertEqual(store.db.execute("SELECT count(*) FROM summaries").fetchone()[0],1)
            finally:
                store.close()
