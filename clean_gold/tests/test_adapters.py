"""Read-only demo adapter contract tests using synthetic broker responses."""
import unittest
from datetime import datetime,timezone
from clean_gold.exchange import GoldMarket,DEMO_HOST
from clean_gold.account import GoldAccount

class MarketStub:
    base_url=DEMO_HOST
    allow_orders=False
    def candles(self,**kwargs):
        self.request=kwargs
        return [{"time":kwargs["end"]-900,"high":2002,"low":1998,"close":2000},
                {"time":kwargs["end"],"high":2003,"low":1999,"close":2001}]
class AccountStub:
    def product(self,symbol):return {"symbol":symbol,"id":123}
    def wallet(self):return {"result":[]}
    def positions(self,pid):return {"product_id":pid}
    def ticker(self,symbol):return {"symbol":symbol}
    def order(self,key):return {"client_order_id":key}

class AdapterTests(unittest.TestCase):
    def test_demo_host(self):
        c=MarketStub();c.base_url="https://example.com"
        with self.assertRaises(ValueError):GoldMarket(c)
    def test_read_only(self):
        c=MarketStub();c.allow_orders=True
        with self.assertRaises(ValueError):GoldMarket(c)
    def test_confirmed_candle(self):
        c=MarketStub();cutoff=datetime(2026,12,21,15,tzinfo=timezone.utc)
        rows=GoldMarket(c).candles("15m",cutoff)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0].close_time,cutoff)
        self.assertEqual(c.request["symbol"],"XAUTUSD")
    def test_account_observation(self):
        r=GoldAccount(AccountStub()).observe()
        self.assertEqual(r["positions"]["product_id"],123)
        self.assertEqual(r["ticker"]["symbol"],"XAUTUSD")
    def test_wrong_product(self):
        c=AccountStub();c.product=lambda _:{"symbol":"BTCUSD","id":123}
        with self.assertRaises(ValueError):GoldAccount(c).product()
    def test_invalid_order_identifier(self):
        with self.assertRaises(ValueError):GoldAccount(AccountStub()).order_observation("x"*33)
