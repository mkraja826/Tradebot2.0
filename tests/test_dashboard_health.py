import json
from pathlib import Path
import tempfile
import unittest
from ops.nexustrade_health_export import summarize_journal
from tradebot.dashboard_health_adapter import read_health_export

class DashboardHealthTests(unittest.TestCase):
    def report(self, directory):
        p = {"generated": 1000, "source": "sanitized_vm_health", "execution_effect": "none",
             "storage": {"total_bytes": 1000, "available_bytes": 100},
             "memory": {"total_bytes": 2000, "available_bytes": 1500},
             "services": [{"unit": "tb2-gold-qa-export.service", "timer_active": True,
                           "state": {"Type": "oneshot", "ActiveState": "inactive", "Result": "success", "MainPID": "0", "ExecMainStatus": "0", "Environment": "secret"},
                           "journal": {"available": False, "errors": 0, "categories": ["secret"]}}]}
        Path(directory, "health.json").write_text(json.dumps(p))
        return p

    def test_missing_stale_and_future_health_does_not_report_green(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertFalse(read_health_export(directory, now=1000)["available"])
            self.report(directory)
            for now in (800, 1131):
                p = read_health_export(directory, now=now)
                self.assertFalse(p["available"])
                self.assertNotIn("storage", p)

    def test_allowlists_and_scheduled_oneshot_status(self):
        with tempfile.TemporaryDirectory() as directory:
            self.report(directory)
            p = read_health_export(directory, now=1030)
            self.assertTrue(p["available"])
            self.assertEqual(p["storage"]["used_percent"], 90)
            qa = next(r for r in p["services"] if r["unit"] == "tb2-gold-qa-export.service")
            self.assertEqual(qa["status"], "scheduled")
            self.assertIsNone(qa["journal"]["errors"])
            self.assertNotIn("secret", json.dumps(p))
            self.assertEqual(p["services"][0]["status"], "unknown")

    def test_journal_reports_only_counts_and_fixed_categories(self):
        raw = '\n'.join(json.dumps(r) for r in [{"PRIORITY": "3", "MESSAGE": "Connection refused secret-token"}, {"PRIORITY": "4", "MESSAGE": "warning secret-password"}, {"PRIORITY": "6", "MESSAGE": "healthy"}])
        p = summarize_journal(raw)
        self.assertEqual(p["errors"], 1)
        self.assertEqual(p["warnings"], 1)
        self.assertEqual(p["categories"], ["connection"])
        self.assertNotIn("secret", json.dumps(p))
        self.assertIsNone(summarize_journal(None)["errors"])

if __name__ == "__main__":
    unittest.main()
