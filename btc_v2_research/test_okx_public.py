import unittest
from decimal import Decimal
from btc_v2_research.okx_public import contract_value, normalize_trade
from btc_v2_research.okx_context import Context

class OKXTests(unittest.TestCase):
    def test_contract_metadata(self):
        self.assertEqual(contract_value(dict(instId="BTC-USDT-SWAP",
            ctValCcy="BTC", ctType="linear", ctVal="0.01", ctMult="1")), Decimal("0.01"))

    def test_foreign_contract(self):
        with self.assertRaises(ValueError):
            contract_value(dict(instId="ETH-USDT-SWAP"))

    def test_trade_units(self):
        row=dict(instId="BTC-USDT-SWAP", side="buy", ts="100000",
                 tradeId="1", px="90000", sz="12")
        self.assertAlmostEqual(normalize_trade(row, "0.01", 101)["size_btc"], .12)
        for now in (99, 111):
            with self.assertRaises(ValueError):
                normalize_trade(row, "0.01", now)

    def test_missing_context(self):
        c=Context("0.01")
        self.assertIsNone(c.observations(100)["liquidations"])
        self.assertIsNone(c.observations(100)["book"])

    def test_shallow_book_not_full_depth(self):
        c=Context("0.01")
        c.ingest(dict(arg=dict(channel="books5"),data=[
            dict(ts="100000", bids=[["90000","3"]], asks=[["90001","1"]])]),101)
        result=c.observations(102)
        self.assertIsNone(result["book"])
        self.assertAlmostEqual(result["book5"]["imbalance"], .5)
        self.assertIsNone(c.observations(130)["book"])

    def test_crossed_book(self):
        c=Context("0.01")
        with self.assertRaises(ValueError):
            c.ingest(dict(arg=dict(channel="books5"),data=[
                dict(ts="100000", bids=[["90002","3"]], asks=[["90001","1"]])]),101)

if __name__ == "__main__":
    unittest.main()
