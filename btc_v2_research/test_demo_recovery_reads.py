"""Bounded read-only retry behavior using synthetic transport failures."""
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from btc_v2_research import test_demo_engine as fixture


class RecoveryReadTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.EngineTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.snapshot=self.f.snapshot()

    def test_transient_read_recovers_with_backoff(self):
        read=Mock(side_effect=[TimeoutError(),ConnectionError(),{"ok":True}])
        with patch("btc_v2_research.demo_engine.time.sleep") as sleep:
            self.assertEqual(self.f.engine._recovery_read(self.snapshot,read,"path"),{"ok":True})
        self.assertEqual(read.call_count,3)
        self.assertEqual([c.args for c in sleep.call_args_list],[(.25,),(.5,)])
        self.assertFalse(self.f.venue.calls)

    def test_nontransient_http_errors_not_retried(self):
        for code in (401,403,404):
            read=Mock(side_effect=HTTPError("https://example.invalid",code,"synthetic",{},None))
            with patch("btc_v2_research.demo_engine.time.sleep") as sleep:
                with self.assertRaises(HTTPError):
                    self.f.engine._recovery_read(self.snapshot,read,"path")
                sleep.assert_not_called()
            self.assertEqual(read.call_count,1)
        self.assertFalse(self.f.venue.calls)

    def test_retries_exhausted(self):
        read=Mock(side_effect=TimeoutError())
        with patch("btc_v2_research.demo_engine.time.sleep"):
            with self.assertRaises(TimeoutError):
                self.f.engine._recovery_read(self.snapshot,read,"path")
        self.assertEqual(read.call_count,3)

    def test_result_after_snapshot_expiry_rejected(self):
        def late(path):
            self.f.now+=31
            return {"ok":True}
        with self.assertRaises(ValueError):
            self.f.engine._recovery_read(self.snapshot,late,"path")
        self.assertFalse(self.f.venue.calls)
