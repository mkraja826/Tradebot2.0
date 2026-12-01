import unittest
from btc_v2_research.orderbook import analyze, bybit_snapshot

class OrderBookTests(unittest.TestCase):
    def test_microprice(self):
        result=analyze([[99,3]],[[101,1]])
        self.assertEqual(result["mid"],100)
        self.assertEqual(result["microprice"],100.5)
        self.assertEqual(result["spread_bps"],200)
    def test_depth(self):
        result=analyze([[99.99,3],[99,1]],[[100.01,1],[101,1]])
        self.assertGreater(result["depth"]["10"]["imbalance"],0)
        self.assertTrue(result["depth"]["50"]["band_covered"])
    def test_crossed(self):
        with self.assertRaises(ValueError):
            analyze([[101,1]],[[100,1]])
    def test_duplicate(self):
        with self.assertRaises(ValueError):
            analyze([[99,1],[99,2]],[[101,1]])
    def test_unsorted(self):
        with self.assertRaises(ValueError):
            analyze([[98,1],[99,1]],[[101,1]])
    def test_partial_coverage(self):
        self.assertFalse(analyze([[99.99,1]],[[100.01,1]])["depth"]["50"]["band_covered"])
    def test_wrong_symbol(self):
        with self.assertRaises(ValueError):
            bybit_snapshot({"retCode":0,"result":{"s":"ETHUSDT"}})
