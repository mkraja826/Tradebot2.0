"""Offline order planning and intent regression."""
import unittest
from datetime import date
from decimal import Decimal
from clean_gold.order_plan import plan
from clean_gold.intent import build_intent

class IntentTests(unittest.TestCase):
    def args(self):
        return dict(ny_date=date(2026,12,21),product_id=123,side="long",
                    reference_price="2000",atr="4.01",tick_size="0.1",
                    equity=10000,available_margin=10000,contract_size=1,lot_step=1,min_lots=1)
    def test_rounding_long(self):
        p=plan("long","2000","4.01","0.1")
        self.assertEqual(p["stop_distance"],Decimal("6.1"))
        self.assertEqual(p["stop"],Decimal("1993.9"))
        self.assertEqual(p["target"],Decimal("2018.3"))
    def test_rounding_short(self):
        p=plan("short","2000","4.01","0.1")
        self.assertEqual(p["stop"],Decimal("2006.1"))
        self.assertEqual(p["target"],Decimal("1981.7"))
    def test_invalid_tick(self):
        with self.assertRaises(ValueError):plan("long","2000.03","4","0.1")
    def test_intent_risk(self):
        p=build_intent(**self.args())
        self.assertEqual(p["status"],"planned")
        self.assertEqual(p["size"],12)
        self.assertLessEqual(p["sizing"]["estimated_stop_cost"],p["sizing"]["risk_budget"])
        self.assertEqual(p["execution_effect"],"none")
    def test_daily_identifier(self):
        a=self.args();p=build_intent(**a)
        a["side"]="short";q=build_intent(**a)
        self.assertEqual(p["client_order_id"],q["client_order_id"])
        a["ny_date"]=date(2026,12,22)
        self.assertNotEqual(p["client_order_id"],build_intent(**a)["client_order_id"])
    def test_no_margin(self):
        a=self.args();a["available_margin"]=0
        self.assertEqual(build_intent(**a)["status"],"insufficient_size")
    def test_invalid_product(self):
        a=self.args();a["product_id"]=0
        with self.assertRaises(ValueError):build_intent(**a)
    def test_leverage_limit(self):
        a=self.args();a["leverage"]=21
        with self.assertRaises(ValueError):build_intent(**a)
