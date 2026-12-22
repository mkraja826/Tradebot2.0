"""Synthetic Delta response mapping regression tests."""
import unittest
from decimal import Decimal
from clean_gold.delta_mapping import map_observation

class MappingTests(unittest.TestCase):
    def args(self):
        return dict(wallet={"result":[{"asset_symbol":"USD","user_id":123,"available_balance":"900"}],"meta":{"net_equity":"1000"}},
            product={"id":456,"symbol":"XAUTUSD","contract_unit_currency":"XAUT","settling_asset":{"symbol":"USD"},
            "quoting_asset":{"symbol":"USD"},"notional_type":"vanilla","tick_size":".1","contract_value":".01"},
            positions={"entry_price":None,"size":0},ticker={"symbol":"XAUTUSD","product_id":456,"mark_price":"2000"},
            expected_account_id="123",expected_product_id=456,leverage=20,lot_step=1,min_lots=1,environment="delta_india_demo")
    def test_flat(self):
        r=map_observation(**self.args())
        self.assertTrue(r.flat)
        self.assertEqual(r.equity,Decimal("1000"))
        self.assertEqual(r.contract_size,Decimal(".01"))
    def test_signed_positions(self):
        for q in (-2,2):
            a=self.args();a["positions"]=[{"product_id":456,"size":q,"margin_mode":"isolated"}]
            self.assertEqual(map_observation(**a).signed_size,q)
    def test_wrong_account(self):
        a=self.args();a["expected_account_id"]="124"
        with self.assertRaises(ValueError):map_observation(**a)
    def test_wrong_product(self):
        a=self.args();a["product"]["contract_unit_currency"]="BTC"
        with self.assertRaises(ValueError):map_observation(**a)
    def test_wrong_ticker(self):
        a=self.args();a["ticker"]["product_id"]=999
        with self.assertRaises(ValueError):map_observation(**a)
    def test_cross_margin(self):
        a=self.args();a["positions"]=[{"product_id":456,"size":2,"margin_mode":"cross"}]
        with self.assertRaises(ValueError):map_observation(**a)
    def test_fractional_position(self):
        a=self.args();a["positions"]=[{"product_id":456,"size":"1.5","margin_mode":"isolated"}]
        with self.assertRaises(ValueError):map_observation(**a)
    def test_multiple_positions(self):
        a=self.args();a["positions"]=[{"product_id":456,"size":q,"margin_mode":"isolated"} for q in (1,-1)]
        with self.assertRaises(ValueError):map_observation(**a)
