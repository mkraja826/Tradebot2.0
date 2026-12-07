import json
import tempfile
import unittest
from pathlib import Path

from tradebot.dashboard_options_adapter import read_options_export

class OptionsExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.path = self.directory / "options-qa.json"
        self.now = 100000
        self.doc = {
            "mode": "sanitized_read_only_options_QA", "account_suffix": "4574",
            "observed_at": self.now, "monitor_observed_at": self.now,
            "monitor_fresh": True, "diagnostic_ready": True, "available_usd": "42.10",
            "positions": 0, "pending_orders": 0, "execution_enabled": False,
            "autonomous_ready": False, "trading_controls_available": False,
            "explicit_margin_mode": "portfolio",
            "margin_mode_source": "authenticated_ws_flat_observation",
            "margin_ws_observed_at": self.now-1, "account_mapping_verified": True,
            "actual_multi_leg_margin_verified": False, "report_errors": {},
            "blockers": {"B1": {"status": "PARTIAL"}},
            "analytics": {"forward": {"available": True, "observed_at": self.now,
                "actual_trading_profitability": False, "values": {"observations": 128, "settled": 0, "pending": 128}}}
        }

    def read(self):
        self.path.write_text(json.dumps(self.doc))
        return read_options_export(self.directory, now=self.now)

    def test_valid_and_no_secret(self):
        self.doc["secret"] = "DO_NOT_FORWARD"
        self.doc["analytics"]["forward"]["values"]["secret"] = "DO_NOT_FORWARD"
        d = self.read()
        self.assertTrue(d["available"])
        self.assertEqual(d["margin_mode"], "portfolio")
        self.assertEqual(d["blockers"]["B1"], "PARTIAL")
        self.assertEqual(d["analytics"]["forward"]["values"]["settled"], 0)
        self.assertEqual(d["available_usd"], "42.10")
        self.assertFalse(d["actual_multi_leg_margin_verified"])
        self.assertNotIn("DO_NOT_FORWARD", json.dumps(d))

    def test_missing_malformed_oversized_and_symlink(self):
        self.assertFalse(read_options_export(self.directory, now=self.now)["available"])
        self.path.write_text("{")
        self.assertFalse(read_options_export(self.directory, now=self.now)["available"])
        self.path.write_text("x"*65537)
        self.assertFalse(read_options_export(self.directory, now=self.now)["available"])
        self.path.unlink()
        target = self.directory / "elsewhere"
        target.write_text(json.dumps(self.doc))
        self.path.symlink_to(target)
        self.assertFalse(read_options_export(self.directory, now=self.now)["available"])

    def test_account_execution_and_freshness(self):
        for key, bad in [("account_suffix", "9999"), ("execution_enabled", True),
                         ("autonomous_ready", True), ("trading_controls_available", True),
                         ("observed_at", self.now-131), ("observed_at", self.now+1)]:
            with self.subTest(key=key, bad=bad):
                old = self.doc[key]
                self.doc[key] = bad
                self.assertFalse(self.read()["available"])
                self.doc[key] = old

    def test_expired_margin_and_monitor(self):
        self.doc["margin_ws_observed_at"] = self.now-86401
        d = self.read()
        self.assertIsNone(d["margin_mode"])
        self.assertEqual(d["blockers"]["B1"], "BLOCKED")
        self.doc["monitor_observed_at"] = self.now-1801
        d = self.read()
        self.assertFalse(d["diagnostic_ready"])
        self.assertIsNone(d["available_usd"])
        self.assertIsNone(d["positions"])

    def test_invalid_balances_and_unknown_errors_are_not_displayed(self):
        for value in ("", " 42.10 ", "1e3", "1_000", "NaN", "-1", "secret", 42):
            with self.subTest(value=value):
                self.doc["available_usd"] = value
                self.assertIsNone(self.read()["available_usd"])
        self.doc["available_usd"] = "0"
        self.assertEqual(self.read()["available_usd"], "0")
        self.doc["report_errors"] = {"monitor": "unavailable"}
        self.assertEqual(self.read()["report_error_count"], 1)
        self.doc["report_errors"]["unexpected"] = "private"
        self.assertIsNone(self.read()["report_error_count"])

    def test_stale_research_never_zero(self):
        self.doc["analytics"]["forward"]["observed_at"] = self.now-86401
        d = self.read()
        self.assertFalse(d["analytics"]["forward"]["available"])
        self.assertEqual(d["analytics"]["forward"]["values"], {})

if __name__ == "__main__":
    unittest.main()
