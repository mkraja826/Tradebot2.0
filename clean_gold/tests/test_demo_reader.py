"""Read-only demo reader contract tests with a synthetic broker module."""
import unittest,sys,types
from unittest.mock import patch
from clean_gold.demo_reader import DemoReader

class FakeDelta:
    def wallet(self):return {"result":[{"asset_symbol":"USD","user_id":123,"available_balance":"900"}],"meta":{"net_equity":"1000"}}
    def product(self,symbol):return {"id":456,"symbol":symbol,"contract_unit_currency":"XAUT","settling_asset":{"symbol":"USD"},"quoting_asset":{"symbol":"USD"},"notional_type":"vanilla","tick_size":".1","contract_value":".01"}
    def positions(self,pid):return {"entry_price":None,"size":0}
    def margined_positions(self,pid):return []
    def ticker(self,symbol):return {"symbol":symbol,"product_id":456,"mark_price":"2000"}
    def order(self,cid):return {"client_order_id":cid,"product_id":456}

class ReaderTests(unittest.TestCase):
    def setUp(self):
        package=types.ModuleType("recover_trading")
        module=types.ModuleType("recover_trading.broker")
        module.DeltaDemo=FakeDelta;module.DEMO_API="https://cdn-ind.testnet.deltaex.org"
        p=patch.dict(sys.modules,{"recover_trading":package,"recover_trading.broker":module})
        p.start();self.addCleanup(p.stop)
        self.module=module;self.broker=FakeDelta()
    def reader(self):
        return DemoReader(self.broker,account_id="123",product_id=456)
    def test_snapshot(self):
        self.assertTrue(self.reader().snapshot(leverage=20,lot_step=1,min_lots=1).flat)

    def test_open_long_snapshot(self):
        self.broker.margined_positions = lambda pid: [{
            'product_id': pid,
            'size': 9935,
            'margin_mode': 'isolated',
            'entry_price': '3626.37'
        }]
        snap = self.reader().snapshot(
            leverage=20,lot_step=1,min_lots=1)
        self.assertFalse(snap.flat)
        self.assertEqual(snap.signed_size,9935)

    def test_open_short_snapshot(self):
        self.broker.margined_positions = lambda pid: [{
            'product_id': pid,
            'size': -9935,
            'margin_mode': 'isolated',
            'entry_price': '3626.37'
        }]
        snap = self.reader().snapshot(
            leverage=20,lot_step=1,min_lots=1)
        self.assertFalse(snap.flat)
        self.assertEqual(snap.signed_size,-9935)

    def test_candle_order_lookup(self):
        cid = 'cg-20261227120800'
        row = self.reader().lookup(cid)
        self.assertEqual(row['client_order_id'],cid)

    def test_lookup(self):
        self.assertEqual(self.reader().lookup("cg-20261221")["product_id"],456)
    def test_invalid_id(self):
        with self.assertRaises(ValueError):self.reader().lookup("other")
    def test_wrong_order(self):
        self.broker.order=lambda cid:{"client_order_id":cid,"product_id":999}
        with self.assertRaises(ValueError):self.reader().lookup("cg-20261221")
    def test_wrong_endpoint(self):
        self.module.DEMO_API="https://example.com"
        with self.assertRaises(ValueError):self.reader()
    def test_wrong_client(self):
        self.broker=object()
        with self.assertRaises(ValueError):self.reader()
