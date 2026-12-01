import unittest
from btc_v2_research.binance_derivatives import normalize

class BinanceDerivativesTests(unittest.TestCase):
    def test_premium(self):
        row=normalize("premium",{"symbol":"BTCUSDT","markPrice":"101","indexPrice":"100","lastFundingRate":"-0.001","time":1700000000000})
        self.assertAlmostEqual(row["premium_bps"],100)
        self.assertEqual(row["funding_rate"],-0.001)
    def test_oi(self):
        row=normalize("oi",{"symbol":"BTCUSDT","openInterest":"12"})
        self.assertEqual(row["open_interest"],12)
        self.assertEqual(row["open_interest_unit"],"BTC")
    def test_positioning(self):
        row=normalize("positioning",[{"symbol":"BTCUSDT","longShortRatio":"1.5"}])
        self.assertEqual(row["long_short_account_ratio"],1.5)
        self.assertEqual(row["positioning_kind"],"account_count_not_notional")
    def test_wrong_symbol(self):
        with self.assertRaises(ValueError):
            normalize("oi",{"symbol":"ETHUSDT"})
    def test_missing_values(self):
        self.assertIsNone(normalize("oi",{"symbol":"BTCUSDT","openInterest":"-1"})["open_interest"])
