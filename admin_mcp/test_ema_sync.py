"""Targeted regression checks for the signed connector candidate."""
import inspect
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import ema_runtime as rt
import tb2_admin as admin


class Reader(unittest.TestCase):
    def setUp(self):
        self.snapshot = dict(rt.SCOPE, engine="Clean Gold EMA", strategy="ema_multiframe",
            schema="recover.gold.ema.reporting.1", runtime_fresh=True, generated=99,
            heartbeat_age_seconds=12, controller=dict(status="no_entry"), orders=[], errors=[],
            broker_available=True, broker=dict(rt.SCOPE, observed_at=99, account_verified=True,
                position_state="flat", signed_contracts=0, open_order_count=0, orders_complete=True,
                equity_usd="100", available_margin_usd="90", configured_leverage="20", mark_price="42"))
        self.gate = dict(symbol="XAUTUSD", environment="demo", version=1, paused=False,
                         commit_sha=rt.COMMIT, manifest_sha256=rt.ARCHIVE_SHA)

    def test_binding(self):
        binding = json.loads(Path(__file__).with_name("EMA-REVIEW-BINDING.json").read_text())
        self.assertEqual((binding["commit"], binding["manifest_sha256"]), (rt.COMMIT, rt.ARCHIVE_SHA))
        self.assertIs(binding["deployment_authorized"], False)
        self.assertEqual(admin._GOLD_RELEASE_UNITS.count(rt.UNIT), 1)

    def test_fresh(self):
        row = rt.validate(self.snapshot, self.gate, 100)
        self.assertTrue(row["broker_available"])
        self.assertEqual(row["entry_pause_state"], "unpaused")
        self.assertEqual(row["controller_status"], "no_entry")

    def test_stale_future_or_wrong_scope(self):
        for change in [dict(generated=101), dict(heartbeat_age_seconds=60),
                       dict(environment="live"), dict(symbol="BTCUSD"),
                       dict(strategy="legacy"), dict(runtime_fresh=False)]:
            with self.assertRaises(ValueError):
                rt.validate(dict(self.snapshot, **change), self.gate, 100)
        for change in [dict(commit_sha="a"*40), dict(manifest_sha256=rt.TREE_SHA),
                       dict(paused=0), dict(environment="live")]:
            with self.assertRaises(ValueError):
                rt.validate(self.snapshot, dict(self.gate, **change), 100)

    def test_unverified_broker_is_not_flat(self):
        for change in [dict(observed_at=20), dict(orders_complete=False), dict(account_verified=False),
                       dict(position_state="long"), dict(equity_usd="NaN")]:
            snapshot = dict(self.snapshot, broker=dict(self.snapshot["broker"], **change))
            row = rt.validate(snapshot, self.gate, 100)
            self.assertFalse(row["broker_available"])
            self.assertNotIn("broker", row)

    def test_detail_binding(self):
        row = rt.validate(self.snapshot, self.gate, 100)
        d = dict(rt.SCOPE, pid=32, commit=rt.COMMIT, manifest=rt.ARCHIVE_SHA, generated=99,
                 heartbeat=97, product_id=181689, session_open=False, bar_open=0, account_suffix="1234",
                 contracts=0, decision="no_entry", ignored="do not export")
        self.assertNotIn("ignored", rt.detail(d, 32, row, 100))
        for change in [dict(pid=31), dict(heartbeat=0), dict(active_count=1), dict(contracts=3)]:
            with self.assertRaises(ValueError):
                rt.detail(dict(d, **change), 32, row, 100)

    def test_registration_and_no_fallback(self):
        registered = {}
        class Server:
            def tool(self):
                return lambda fn: registered.setdefault(fn.__name__, fn)
        admin.register(Server(), object(), object())
        self.assertEqual(len(registered), 76)
        self.assertEqual(list(inspect.signature(registered["gold_reconcile"]).parameters),
                         ["commit_sha", "manifest_sha256"])
        self.assertEqual(registered["gold_reconcile"]("0"*40, "0"*64)["status"], "ema_binding_mismatch")
        with patch.object(rt, "service", side_effect=OSError):
            for name in ("gold_control_status","gold_execution_health","gold_broker_evidence",
                         "gold_resume_preflight","gold_restart_preflight"):
                row = registered[name]()
                self.assertFalse(row["operation_authorized"])
                self.assertNotIn("725b57d", json.dumps(row))
        for name in ("gold_macro_status","gold_v2_entry_journal","gold_v2_qa_report",
                     "btc_v3_logs","btc_v3_health","btc_v3_qa_report"):
            self.assertEqual(registered[name]()["status"], "unsupported_legacy")


if __name__ == "__main__":
    unittest.main()
