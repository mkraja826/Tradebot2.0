import unittest
from unittest.mock import Mock

from recover_trading.broker import BrokerError
from research.gold_v23.broker_observation import lookup_order
from research.gold_v23.execution_contract import Scope


class HistoryFallbackTests(unittest.TestCase):

    def setUp(self):
        self.scope = Scope("12345", 777)
        self.b = Mock()
        self.b._request.side_effect = self.request
        self.row = {
            "id": 333,
            "product_id": 777,
            "client_order_id": "entry-1",
            "user_id": 12345,
        }
        self.b.order.side_effect = BrokerError(
            exchange_code="order_not_found"
        )
        self.b.history_response = {
            "result": [self.row],
            "meta": {},
        }

    def request(self, method, path, **kwargs):
        if method != "GET" or kwargs.get("auth") is not True:
            raise AssertionError("unexpected request")
        if path == "/v2/orders/history":
            return self.b.history_response
        raise BrokerError(exchange_code="order_not_found")

    def lookup(self):
        return lookup_order(
            self.b, self.scope, client_id="entry-1"
        )

    def test_history_fallback(self):
        self.assertEqual(self.lookup(), self.row)

    def test_history_428_orders(self):
        rows=[self.row]+[
            dict(
                id=1000+i,
                product_id=777,
                client_order_id=f"other-{i}",
                user_id=12345
            )
            for i in range(427)
        ]

        def request(method,path,**kwargs):
            self.assertEqual(method,"GET")
            self.assertEqual(path,"/v2/orders/history")
            self.assertTrue(kwargs["auth"])

            params=kwargs["params"]
            offset=int(params.get("after",0))
            end=min(offset+50,len(rows))

            return {
                "result":rows[offset:end],
                "meta":{
                    "after":str(end)
                    if end<len(rows) else None
                }
            }

        self.b._request.side_effect=request

        self.assertEqual(self.lookup(),self.row)
        self.assertEqual(self.b._request.call_count,9)

    def test_direct_lookup(self):
        self.b.order.side_effect = None
        self.b.order.return_value = self.row
        self.assertEqual(self.lookup(), self.row)
        self.b._request.assert_not_called()

    def test_wrong_account(self):
        self.row["user_id"] = 999
        with self.assertRaises(ValueError):
            self.lookup()

    def test_wrong_product(self):
        self.row["product_id"] = 999
        with self.assertRaises(ValueError):
            self.lookup()

    def test_duplicate_orders(self):
        self.b.history_response["result"] = [
            self.row, dict(self.row)
        ]
        with self.assertRaises(ValueError):
            self.lookup()

    def test_missing_order(self):
        self.b.history_response["result"] = []
        with self.assertRaises(ValueError):
            self.lookup()

    def test_auth_failure_no_fallback(self):
        self.b.order.side_effect = BrokerError(
            exchange_code="invalid_api_key"
        )
        with self.assertRaises(BrokerError):
            self.lookup()
        self.b._request.assert_not_called()

    def test_numeric_lookup_fallback(self):
        self.assertEqual(
            lookup_order(self.b, self.scope, order_id=333),
            self.row
        )


if __name__ == "__main__":
    unittest.main()
