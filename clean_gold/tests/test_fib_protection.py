"""Offline checks of the demo execution path, with no exchange calls."""
from decimal import Decimal
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock
from tempfile import TemporaryDirectory
from datetime import date
from pathlib import Path

from clean_gold.demo_execution import DemoExecution
from clean_gold.demo_reader import DemoReader
from clean_gold.execution_ledger import ExecutionLedger
from clean_gold.runtime_config import RuntimeConfig
from clean_gold.protection import verify_protection


class FixedProtectionTests(TestCase):
    def test_brackets(self):
        for strategy in ("fib_1h", "fib_1h_15m"):
            for side, sign in (("buy", 1), ("sell", -1)):
                with self.subTest(strategy=strategy, side=side), TemporaryDirectory() as tmp:
                    config = RuntimeConfig("123", 181689)
                    reader = object.__new__(DemoReader)
                    snap = SimpleNamespace(product_id=181689, signed_size=sign, flat=False,
                                           tick_size=Decimal("0.01"))
                    reader.snapshot = Mock(return_value=snap)
                    ledger = ExecutionLedger(str(Path(tmp) / "demo.sqlite"))
                    execution = DemoExecution(reader, ledger)
                    self.assertEqual(execution.check_fib_position(config)["status"], "protection_unverified")
                    payload = dict(client_order_id="cg-20261229120000", product_id=181689, size=1,
                                   side=side, reduce_only=False, strategy=strategy, impulse_key="1:123",
                                   bracket_stop_loss_price=str(100-sign),
                                   bracket_take_profit_price=str(100+10*sign))
                    cid = payload["client_order_id"]
                    self.assertTrue(ledger.reserve(date(2026, 12, 29), payload))
                    self.assertTrue(ledger.claim(cid))
                    ledger.record(cid, dict(payload, id=111, state="closed", unfilled_size=0, average_fill_price="100"))
                    orders = [dict(id=i, product_id=181689, size=1, side="sell" if sign > 0 else "buy",
                                   state="pending", bracket_order=True, reduce_only=True,
                                   stop_trigger_method="mark_price", stop_order_type=k, stop_price=p)
                              for i, k, p in ((1, "stop_loss_order", 100-sign),
                                              (2, "take_profit_order", 100+10*sign))]
                    reader.complete_order_observation = Mock(return_value=orders)
                    self.assertEqual(execution.check_fib_position(config)["status"], "fixed_brackets_verified")
                    orders.pop()
                    self.assertEqual(execution.check_fib_position(config)["status"], "protection_unverified")
                    snap.flat = True
                    self.assertIsNone(execution.check_fib_position(config))

    def test_strategy_ratios(self):
        for strategy in ("fib_1h", "fib_1h_15m", "ema_multiframe_volumatic_v42", None):
            for ratio in (3, 10):
                result = verify_protection("buy", 100, 99, 100+ratio, "0.01", strategy=strategy)
                self.assertEqual(result["valid"], ratio == (10 if strategy in ("fib_1h", "fib_1h_15m") else 3))
