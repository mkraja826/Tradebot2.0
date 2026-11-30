import unittest
from unittest.mock import MagicMock as Mock
from urllib.error import HTTPError
from btc_v2_research.public_probe import validate, probe, freshness

FIXTURES = {
    "bybit": {"retCode":0,"result":{"list":[{"symbol":"BTCUSDT","lastPrice":"100"}]}},
    "binance": {"symbol":"BTCUSDT","price":"100"},
    "delta": {"success":True,"result":{"symbol":"BTCUSD","close":"100"}},
    "coinbase": {"price":"100"},
    "deribit": {"result":{"instrument_name":"BTC-PERPETUAL","last_price":100}},
}

class PublicProbeTests(unittest.TestCase):
    def test_valid_providers(self):
        for provider, payload in FIXTURES.items():
            with self.subTest(provider=provider):
                self.assertEqual(validate(provider,payload),100)
    def test_invalid_prices(self):
        for price in ("NaN","Infinity","0","-1",True,None):
            with self.subTest(price=price):
                with self.assertRaises((ValueError,TypeError)):
                    validate("coinbase",{"price":price})
    def test_symbol_mismatch(self):
        with self.assertRaises(ValueError):
            validate("binance",{"symbol":"ETHUSDT","price":"100"})
    def test_provider_errors(self):
        for provider,payload in (("bybit",{"retCode":1}),("delta",{"success":False}),("deribit",{"error":{"code":1}})):
            with self.subTest(provider=provider):
                with self.assertRaises(ValueError):
                    validate(provider,payload)
    def test_rate_limit(self):
        opener=Mock()
        opener.open.side_effect=HTTPError("https://example.invalid",429,"limit",{},None)
        result=probe("binance",opener)
        self.assertEqual(result["error"],"rate_limited")
        self.assertEqual(result["status"],"failed")
    def test_oversize(self):
        opener=Mock()
        opener.open.return_value.__enter__.return_value.read.return_value=b"x"*262145
        self.assertEqual(probe("coinbase",opener)["status"],"failed")
    def test_success_is_not_freshness(self):
        opener=Mock()
        opener.open.return_value.__enter__.return_value.read.return_value=b'{"price":"100"}'
        result=probe("coinbase",opener)
        self.assertEqual(result["status"],"schema_valid")
        self.assertEqual(result["freshness"],"unverified")
    def test_timestamp_classification(self):
        for age, expected in ((0,"recent"),(30,"recent"),(31,"stale"),(-6,"future")):
            with self.subTest(age=age):
                self.assertEqual(freshness("binance",{"time":(1700000000-age)*1000},1700000000)["freshness"],expected)
    def test_missing_timestamp(self):
        self.assertEqual(freshness("deribit",{},1700000000)["freshness"],"unverified")
    def test_coinbase_timestamp(self):
        self.assertEqual(freshness("coinbase",{"time":"2023-11-14T22:13:20Z"},1700000000)["freshness"],"recent")
    def test_response_time_not_trade_time(self):
        self.assertEqual(freshness("bybit",{"time":1700000000000},1700000000)["freshness"],"unverified")
    def test_timeout(self):
        opener=Mock()
        opener.open.side_effect=TimeoutError()
        self.assertEqual(probe("coinbase",opener)["status"],"failed")

if __name__ == "__main__":
    unittest.main()
