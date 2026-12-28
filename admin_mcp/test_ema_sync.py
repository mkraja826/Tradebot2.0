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
        self.assertEqual((binding["commit"], binding["manifest_sha256"]), (rt.REVIEW_PROFILE.commit, rt.REVIEW_PROFILE.manifest))
        self.assertEqual(binding["strategy"], rt.REVIEW_PROFILE.strategy)
        self.assertIs(binding["deployment_authorized"], False)
        self.assertEqual(admin._GOLD_RELEASE_UNITS.count(rt.UNIT), 1)

    def test_fresh(self):
        row = rt.validate(self.snapshot, self.gate, 100)
        self.assertTrue(row["broker_available"])
        self.assertEqual(row["entry_pause_state"], "unpaused")
        self.assertEqual(row["controller_status"], "no_entry")

    def test_previous_policy_is_not_current_authority(self):
        gate = dict(self.gate, commit_sha=rt.PREVIOUS_ENTRY[0], manifest_sha256=rt.PREVIOUS_ENTRY[1])
        row = rt.validate(self.snapshot, gate, 100)
        self.assertTrue(row["broker_available"])
        self.assertFalse(row["entry_record"]["matches_review_binding"])
        self.assertEqual(row["reported_blocker"], "entry_release_mismatch")
        self.assertEqual(row["entry_pause_state"], "unverified")
        with self.assertRaises(ValueError):
            rt.validate(self.snapshot, dict(gate, manifest_sha256=rt.ARCHIVE_SHA), 100)

    def test_v42_and_legacy_reports_distinct(self):
        profile = rt.V42_PROFILE
        snap = dict(self.snapshot, strategy=profile.strategy, runtime_commit=profile.commit,
                    runtime_manifest=profile.manifest, runtime_pid=42)
        gate = dict(self.gate,commit_sha=profile.commit,manifest_sha256=profile.manifest)
        row = rt.validate(snap,gate,100,profile,rt.REVIEW_PROFILE,pid=42)
        self.assertTrue(row["entry_record"]["matches_review_binding"])
        self.assertTrue(row["broker_available"])
        for change in (dict(strategy="ema_multiframe"),dict(runtime_commit=rt.COMMIT),
                       dict(runtime_manifest=rt.ARCHIVE_SHA),dict(runtime_pid=43)):
            with self.assertRaises(ValueError):
                rt.validate(dict(snap,**change),gate,100,profile,rt.REVIEW_PROFILE,pid=42)
        old = rt.validate(self.snapshot,self.gate,100,rt.LEGACY_PROFILE,rt.REVIEW_PROFILE)
        self.assertTrue(old["entry_record"]["matches_runtime_release"])
        self.assertFalse(old["entry_record"]["matches_review_binding"])
        self.assertEqual(old["entry_pause_state"],"unverified")
        mismatch=rt.validate(snap,self.gate,100,profile,rt.REVIEW_PROFILE,pid=42)
        self.assertEqual(mismatch["reported_blocker"],"entry_release_mismatch")

    def test_v42_inventory_profile_is_exact(self):
        self.assertEqual(rt.profile_for_path(rt.release_path(rt.V42_PROFILE)),rt.V42_PROFILE)
        self.assertEqual(rt.profile_for_path(rt.RELEASE),rt.LEGACY_PROFILE)
        self.assertIsNone(rt.profile_for_path(rt.CURRENT.parent/"unverified"))
        self.assertEqual(rt.V42_PROFILE.file_limit,79)

    def test_filled_entry_is_not_protection(self):
        self.snapshot["broker"].update(position_state="long", signed_contracts=3)
        self.snapshot["orders"] = [dict(ny_date="2026-12-27", state="closed")]
        row = rt.validate(self.snapshot, self.gate, 100)
        self.assertTrue(row["position_without_visible_orders"])
        self.assertFalse(row["protection_verified"])
        d = dict(rt.SCOPE, pid=32, commit=rt.COMMIT, manifest=rt.ARCHIVE_SHA, generated=99,
                 heartbeat=97, product_id=181689, session_open=True, bar_open=0, account_suffix="1234",
                 contracts=3, decision="no_entry", active_count=0, active=[],
                 last_entry=dict(side="buy", order_state="closed", filled="3", average_fill="42",
                                 requested_stop="41", requested_target="45", client_id="private"))
        entry = rt.detail(d, 32, row, 100)["last_entry"]
        self.assertFalse(entry["active_protection_verified"])
        self.assertNotIn("client_id", entry)
        self.assertEqual(entry["requested_stop"], "41")
        self.snapshot["broker"].update(open_order_count=2)
        row = rt.validate(self.snapshot, self.gate, 100)
        self.assertFalse(row["position_without_visible_orders"])
        self.assertFalse(row["protection_verified"])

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
        with patch.object(admin, "read_service"), patch.object(admin, "command",
                return_value={"exit_code": 1, "stdout": "", "stderr": "permission denied"}), \
                patch.object(rt, "service", side_effect=OSError):
            diagnostic = registered["service_diagnostics"](rt.UNIT)
            self.assertIsNone(diagnostic["counts"])
            self.assertFalse(diagnostic["heartbeat_fresh"])
            self.assertEqual(diagnostic["journal_status"], "permission_limited")
            self.assertIsNone(registered["service_logs"](rt.UNIT)["counts"])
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
