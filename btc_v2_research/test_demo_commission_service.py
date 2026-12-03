import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


@unittest.skipUnless(os.name == "posix", "service uses Linux flock/systemd")
class CommissionServiceTests(unittest.TestCase):
    def setUp(self):
        from btc_v2_research import demo_commission_service
        self.service = demo_commission_service

    def test_credentials_do_not_inherit_gold(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "credentials"
            path.write_text('RECOVER_BTC_DEMO_KEY="fake-btc"\n'
                            'RECOVER_BTC_DEMO_SECRET=fake-secret\n'
                            'RECOVER_GOLD_DEMO_KEY=fake-gold\n')
            self.assertEqual(self.service.credentials(path), ("fake-btc", "fake-secret"))
            path.write_text('RECOVER_BTC_DEMO_KEY=one\nRECOVER_BTC_DEMO_KEY=two\n')
            with self.assertRaises(ValueError):
                self.service.credentials(path)

    def test_independent_identity_evidence_and_foreign_wallet_rejection(self):
        evidence = dict(source="https://demo.delta.exchange/app/account/subaccounts",
                        observed_utc="2026-11-30T00:00:00Z", selected_account="Btc",
                        btc_id="11", parent_id="22", gold_id="33",
                        btc_margin_mode="isolated", gold_margin_mode="isolated",
                        independent_ui_membership_observed=True)
        from datetime import datetime
        now = datetime.fromisoformat(evidence["observed_utc"]).timestamp()
        result = self.service.check_evidence(evidence, [dict(user_id="11")], now=now+60)
        self.assertTrue(result["parent_membership_verified"])
        for rows in ([dict(user_id="22")], [dict(user_id="33")], []):
            with self.assertRaises(ValueError):
                self.service.check_evidence(evidence, rows, now=now+60)
        for timestamp in (now-1, now+86401):
            with self.assertRaises(ValueError):
                self.service.check_evidence(evidence, [dict(user_id="11")], now=timestamp)
        evidence["gold_id"] = "11"
        with self.assertRaises(ValueError):
            self.service.check_evidence(evidence, [dict(user_id="11")], now=now+60)

    def test_protection_is_inspected_without_identity_claim_or_adoption(self):
        positions = [dict(product_id=84, product_symbol="BTCUSD", size=-33)]
        order = dict(id=1, product_id=84, product_symbol="BTCUSD", size=33,
                     unfilled_size=33, side="buy", reduce_only=True,
                     stop_order_type="stop_loss_order", stop_trigger_method="mark_price",
                     stop_price="61000")
        result = self.service.protection_snapshot(positions, [order], "60000")
        self.assertTrue(result["protection_structure_verified"])
        self.assertFalse(result["account_identity_verified"])
        self.assertFalse(result["orders_adopted"])
        order["unfilled_size"] = 32
        self.assertFalse(self.service.protection_snapshot(positions, [order], "60000")
                         ["protection_structure_verified"])
        order["unfilled_size"] = 33
        order["product_symbol"] = "XAUTUSD"
        self.assertFalse(self.service.protection_snapshot(positions, [order], "60000")
                         ["protection_structure_verified"])

    def test_partial_exchange_failure_still_evaluates_market_and_never_enables(self):
        class FailedTransport:
            def get(self, path):
                raise PermissionError("do not log this private error")
        market = dict(context=dict(status="observed", regime={}, candidates={}),
                      weighted=dict(asof=100,features={"structure":1}))
        with patch.object(self.service, "market_context", return_value=market):
            report = self.service.cycle(FailedTransport(),
                                       candle_collector=lambda: dict(asof=100,five=[]))
        self.assertEqual(report["market_status"], "observed")
        self.assertEqual(report["account_error_type"], "PermissionError")
        self.assertFalse(report["execution_eligible"])
        self.assertNotIn("private error", json.dumps(report))

    def test_atomic_stop_and_target_health_matches_engine_structure_without_adopting(self):
        positions=[dict(product_id=84,product_symbol='BTCUSD',size=8)]
        stop=dict(id=1,product_id=84,product_symbol='BTCUSD',size=8,unfilled_size=8,
                  side='sell',reduce_only=True,stop_order_type='stop_loss_order',
                  stop_trigger_method='mark_price',stop_price='59000')
        target=dict(stop,id=2,stop_order_type='take_profit_order',stop_price='62000')
        result=self.service.protection_snapshot(positions,[stop,target],'60000')
        self.assertTrue(result['protection_structure_verified'])
        self.assertFalse(result['orders_adopted']);self.assertFalse(result['account_identity_verified'])
        for changes in (dict(reduce_only=False),dict(side='buy'),dict(unfilled_size=7),
                        dict(stop_trigger_method='last_traded_price'),dict(stop_price='59999'),
                        dict(product_symbol='XAUTUSD'),dict(stop_order_type='unknown')):
            with self.subTest(changes=changes):
                bad=dict(target,**changes)
                self.assertFalse(self.service.protection_snapshot(positions,[stop,bad],'60000')
                                 ['protection_structure_verified'])
        self.assertFalse(self.service.protection_snapshot(positions,[stop,dict(stop,id=3)],'60000')
                         ['protection_structure_verified'])

    def test_market_failure_does_not_stop_account_protection_inspection(self):
        class ReadTransport:
            def get(self, path):
                return {
                    "/v2/products/BTCUSD": dict(id=84, symbol="BTCUSD", state="live",
                        trading_status="operational", contract_type="perpetual_futures",
                        contract_value="0.001", tick_size="0.1"),
                    "/v2/products/84/orders/leverage": dict(product_id=84, leverage="20"),
                    "/v2/tickers/BTCUSD": dict(mark_price="60000"),
                    "/v2/positions/margined": [],
                    "/v2/wallet/balances": [dict(user_id="private-account")],
                }[path]
            def pages(self, path, params):
                if params != {"states": "open,pending"}:
                    raise ValueError("active order state filter required")
                return []
        def fail():
            raise ValueError("private raw response")
        report = self.service.cycle(ReadTransport(), candle_collector=fail)
        self.assertEqual(report["account_snapshot_status"], "observed")
        self.assertEqual(report["protection_status"], "flat")
        self.assertFalse(report["execution_eligible"])
        self.assertNotIn("private-account", json.dumps(report))
        self.assertNotIn("private raw response", json.dumps(report))

    def test_durable_redacted_health_and_worker_exclusion(self):
        from btc_v2_research.demo_worker_lock import exclusive_worker
        with tempfile.TemporaryDirectory() as directory:
            os.chmod(directory, 0o700)
            with patch("builtins.print"):
                self.service.run(None, directory, max_cycles=1,
                                 runner=lambda _: dict(execution_eligible=False))
            report = json.loads((Path(directory) / "health.json").read_text())
            self.assertFalse(report["execution_eligible"])
            self.assertGreater(report["updated_at"], 0)
            with exclusive_worker(directory):
                with self.assertRaises(RuntimeError):
                    self.service.run(None, directory, max_cycles=1)

    def test_read_transport_cannot_send_to_main_or_write(self):
        from btc_v2_research.demo_transport import DemoTransport
        with self.assertRaises(ValueError):
            DemoTransport("fake", "fake", endpoint="https://api.india.delta.exchange")
        transport = DemoTransport("fake", "fake")
        for path in ("/v2/sub_accounts", "/v2/products/85/orders/leverage",
                     "https://api.india.delta.exchange/v2/orders"):
            with self.assertRaises(ValueError):
                transport.get(path)

    def test_missing_binding_is_a_redacted_failed_wallet_commission(self):
        from btc_v2_research.demo_read_commission import commission_wallet
        result = commission_wallet(key="fake", secret="fake", btc_id=None,
                                   parent_id=None, gold_id=None)
        self.assertFalse(result["wallet_identity_verified"])
        self.assertEqual(result["failure_type"], "ValueError")
        self.assertNotIn("fake", json.dumps(result))


if __name__ == "__main__":
    unittest.main()
