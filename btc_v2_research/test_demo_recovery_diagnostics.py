"""Recovery diagnostics regressions: no change to order authorization or state."""
import unittest
from unittest.mock import patch
from btc_v2_research import test_demo_engine as fixture


class RecoveryDiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.EngineTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)

    def test_reserved_intent_is_counted_and_preserved(self):
        with patch.object(self.f.engine, "authorize", side_effect=[True, False]):
            self.assertEqual(self.f.entry()["status"], "blocked_before_send")
        before = self.f.journal.pending()
        self.assertEqual(before[0][3], "reserved")
        result = self.f.engine.reconcile(self.f.snapshot())
        self.assertEqual(result["reason"], "unresolved_intents")
        self.assertEqual(result["reserved_count"], 1)
        self.assertEqual(result["uncertain_count"], 0)
        self.assertEqual(result["pending_count"], 1)
        self.assertEqual(self.f.journal.pending(), before)
        self.assertFalse(self.f.venue.calls)
        self.assertTrue(any(e.get("reason") == "reserved_before_transmission"
                            for e in self.f.journal.qa_recent()))

    def test_failed_lookup_is_reported_without_retrying_order(self):
        self.f.venue.mode = "network_before"
        self.assertEqual(self.f.entry()["status"], "uncertain")
        before = self.f.journal.pending()
        result = self.f.engine.reconcile(self.f.snapshot())
        self.assertEqual(result["reason"], "unresolved_intents")
        self.assertEqual(result["uncertain_count"], 1)
        self.assertEqual(self.f.journal.pending(), before)
        self.assertEqual(len(self.f.venue.calls), 1)
        events = self.f.journal.qa_recent()
        self.assertTrue(any(e.get("reason") == "broker_order_lookup_failed"
                            for e in events))
        self.assertNotIn("private network", str(events))

    def test_mismatched_lookup_remains_blocked(self):
        self.f.venue.mode = "timeout_after"
        self.assertEqual(self.f.entry()["status"], "uncertain")
        self.f.venue.mode = None
        before = self.f.journal.pending()
        with patch.object(self.f.engine, "_matches", return_value=False):
            self.f.engine.reconcile(self.f.snapshot())
        self.assertEqual(self.f.journal.pending(), before)
        self.assertEqual(len(self.f.venue.calls), 1)
        self.assertTrue(any(e.get("reason") == "broker_order_fields_mismatch"
                            for e in self.f.journal.qa_recent()))
