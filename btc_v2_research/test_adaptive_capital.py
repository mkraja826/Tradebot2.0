"""Simulated broker sizing; no transport or order transmission."""
import copy
import unittest
from decimal import Decimal
from btc_v2_research.demo_account_binding import Binding
from btc_v2_research.demo_capital import capital
from btc_v2_research.test_demo_engine import WALLET, PRODUCT

class AdaptiveCapitalTests(unittest.TestCase):
    def size(self, allocation="0.20", wallet=None, product=None, leverage=20):
        return capital(binding=Binding("11","22","33"),wallet=copy.deepcopy(WALLET if wallet is None else wallet),
                       product=copy.deepcopy(PRODUCT if product is None else product),
                       leverage=dict(product_id=84,leverage=leverage),mark="60000",allocation=allocation)
    def test_four_tiers_and_default_compatibility(self):
        for tier,qty in [("0.05",16),("0.10",33),("0.15",50),("0.20",66)]:
            with self.subTest(tier=tier):
                r=self.size(tier)
                self.assertEqual(r["quantity"],qty)
                self.assertEqual(r["allocation"],tier)
                self.assertEqual(r["leverage"],20)
                self.assertLessEqual(Decimal(r["required_margin_usd"]),Decimal(r["margin_budget_usd"]))
        self.assertEqual(self.size(),self.size("0.20"))
    def test_invalid_tiers(self):
        for tier in ["0","0.04","0.06","0.21","1","-0.05","NaN",True]:
            with self.subTest(tier=tier),self.assertRaises(ValueError):self.size(tier)
    def test_available_margin_and_fees(self):
        w=copy.deepcopy(WALLET);w["result"][0]["available_balance"]="30"
        r=self.size("0.05",wallet=w)
        self.assertEqual(r["quantity"],9)
        self.assertLessEqual(Decimal(r["required_margin_usd"])+Decimal("0.06")*r["quantity"],Decimal("30"))
    def test_no_minimum_lot_round_up(self):
        w=copy.deepcopy(WALLET);w["result"][0]["available_balance"]="1"
        r=self.size("0.05",wallet=w)
        self.assertEqual(r["quantity"],0)
        self.assertFalse(r["entry_sizing_verified"])
    def test_leverage_and_account_binding(self):
        with self.assertRaises(ValueError):self.size("0.05",leverage=10)
        w=copy.deepcopy(WALLET);w["result"][0]["user_id"]="33"
        with self.assertRaises(ValueError):self.size("0.05",wallet=w)
    def test_exchange_position_limit(self):
        p=copy.deepcopy(PRODUCT);p["position_size_limit"]=5
        self.assertEqual(self.size("0.20",product=p)["quantity"],5)
