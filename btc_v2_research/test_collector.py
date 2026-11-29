import unittest
from unittest.mock import Mock
from btc_v2_research.collector import collect_one, collect_all

class CollectorTests(unittest.TestCase):
    def test_retry_then_success(self):
        fetch=Mock(side_effect=[{"status":"failed","error":"http_503"},{"status":"schema_valid","freshness":"recent"}])
        sleep=Mock()
        row=collect_one("bybit",fetch,sleep)
        self.assertEqual(row["attempt_count"],2)
        sleep.assert_called_once_with(1)
        self.assertTrue(row["usable_recent"])
    def test_retry_bound(self):
        fetch=Mock(return_value={"status":"failed","error":"TimeoutError"})
        sleep=Mock()
        self.assertEqual(collect_one("delta",fetch,sleep)["attempt_count"],3)
        self.assertEqual([c.args[0] for c in sleep.call_args_list],[1,2])
    def test_no_retry_on_throttle(self):
        fetch=Mock(return_value={"status":"failed","error":"rate_limited"})
        sleep=Mock()
        self.assertEqual(collect_one("binance",fetch,sleep)["attempt_count"],1)
        sleep.assert_not_called()
    def test_unknown_freshness_not_usable(self):
        row=collect_one("coinbase",lambda p:{"status":"schema_valid","freshness":"unverified"})
        self.assertFalse(row["usable_recent"])
        self.assertEqual(row["market_type"],"spot")
    def test_all_providers(self):
        report=collect_all(lambda p:{"provider":p,"status":"schema_valid","freshness":"recent"})
        self.assertEqual(report["recent_count"],5)
        self.assertEqual(report["expected_count"],5)
        self.assertEqual({r["quote_currency"] for r in report["providers"]},{"USD","USDT"})
