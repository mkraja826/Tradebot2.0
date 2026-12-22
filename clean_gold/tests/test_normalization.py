"""Offline normalized observation contract tests."""
import unittest
from decimal import Decimal
from clean_gold.normalization import normalize

class NormalizationTests(unittest.TestCase):
    def args(self):
        return dict(environment="delta_india_demo",expected_account_id="123",account_id="123",
                    product_id=456,symbol="XAUTUSD",equity="10000.25",available_margin="9000",
                    mark="2000.10",tick_size=".1",contract_size=".01",lot_step=1,
                    min_lots=1,signed_size=0,leverage=20)
    def test_decimal_precision(self):
        r=normalize(**self.args())
        self.assertEqual(r.equity,Decimal("10000.25"))
        self.assertEqual(r.contract_size,Decimal(".01"))
    def test_positions(self):
        for size in (-3,0,3):
            a=self.args();a["signed_size"]=size
            self.assertEqual(normalize(**a).flat,size==0)
    def test_wrong_account(self):
        a=self.args();a["account_id"]="124"
        with self.assertRaises(ValueError):normalize(**a)
    def test_wrong_environment(self):
        a=self.args();a["environment"]="production"
        with self.assertRaises(ValueError):normalize(**a)
    def test_wrong_symbol(self):
        a=self.args();a["symbol"]="BTCUSD"
        with self.assertRaises(ValueError):normalize(**a)
    def test_margin(self):
        a=self.args();a["available_margin"]=11000
        with self.assertRaises(ValueError):normalize(**a)
    def test_leverage(self):
        a=self.args();a["leverage"]=21
        with self.assertRaises(ValueError):normalize(**a)
    def test_invalid_tick(self):
        for tick in ("NaN","Infinity","0","-1"):
            a=self.args();a["tick_size"]=tick
            with self.assertRaises(ValueError):normalize(**a)
