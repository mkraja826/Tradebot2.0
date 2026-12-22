"""Offline bracket payload tests; no broker calls."""
import unittest
from decimal import Decimal
from clean_gold.demo_order import bracket_payload
from clean_gold.normalization import normalize

class DemoOrderTests(unittest.TestCase):
    def snapshot(self,**changes):
        a=dict(environment="delta_india_demo",expected_account_id="123",account_id="123",
            product_id=456,symbol="XAUTUSD",equity=1000,available_margin=900,mark=2000,
            tick_size=".1",contract_size=".01",lot_step=1,min_lots=1,signed_size=0,leverage=20)
        a.update(changes);return normalize(**a)
    def intent(self,**changes):
        a=dict(scope="demo",symbol="XAUTUSD",status="planned",product_id=456,side="buy",
            size=2,client_order_id="cg-20261221",reference_price="2000",stop_loss="1990",take_profit="2030")
        a.update(changes);return a
    def test_long(self):
        r=bracket_payload(self.intent(),self.snapshot())
        self.assertEqual(r["bracket_stop_loss_price"],"1990")
        self.assertEqual(r["bracket_take_profit_price"],"2030")
        self.assertEqual(r["bracket_stop_trigger_method"],"mark_price")
    def test_short(self):
        r=bracket_payload(self.intent(side="sell",stop_loss="2010",take_profit="1970"),self.snapshot())
        self.assertEqual(r["side"],"sell")
    def test_wrong_scope(self):
        with self.assertRaises(ValueError):bracket_payload(self.intent(scope="live"),self.snapshot())
    def test_open_position(self):
        with self.assertRaises(ValueError):bracket_payload(self.intent(),self.snapshot(signed_size=1))
    def test_wrong_ratio(self):
        with self.assertRaises(ValueError):bracket_payload(self.intent(take_profit="2020"),self.snapshot())
    def test_tick(self):
        with self.assertRaises(ValueError):bracket_payload(self.intent(stop_loss="1990.01"),self.snapshot())
    def test_mark_outside(self):
        with self.assertRaises(ValueError):bracket_payload(self.intent(),self.snapshot(mark=1980))
    def test_lot_step(self):
        with self.assertRaises(ValueError):bracket_payload(self.intent(size=3),self.snapshot(lot_step=2))
