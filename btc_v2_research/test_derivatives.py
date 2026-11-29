import unittest
from btc_v2_research.derivatives import normalize, oi_change, number

class DerivativesTests(unittest.TestCase):
    def test_bybit(self):
        row=normalize("bybit",{"retCode":0,"result":{"list":[{"symbol":"BTCUSDT","lastPrice":"100","markPrice":"101","indexPrice":"100","openInterest":"10","fundingRate":"-0.001"}]}})
        self.assertAlmostEqual(row["premium_bps"],100)
        self.assertEqual(row["open_interest_unit"],"BTC")
        self.assertEqual(row["funding_rate"],-0.001)
    def test_deribit_missing(self):
        row=normalize("deribit",{"result":{"instrument_name":"BTC-PERPETUAL","last_price":100}})
        self.assertIsNone(row["premium_bps"])
        self.assertIsNone(row["open_interest"])
    def test_change(self):
        a={"provider":"bybit","open_interest_unit":"BTC","open_interest":100}
        self.assertAlmostEqual(oi_change(a,{**a,"open_interest":110}),10)
        self.assertIsNone(oi_change(a,{**a,"open_interest_unit":"USD"}))
    def test_invalid_numbers(self):
        for value in (True,"NaN","Infinity",None,"bad"):
            self.assertIsNone(number(value))
