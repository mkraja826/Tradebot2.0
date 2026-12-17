import unittest
from research.gold_v23.lifecycle_analytics import LifecycleMetrics,closure_latency,elapsed

class LifecycleAnalyticsTests(unittest.TestCase):
    def test_actual_exchange_exit_only(self):
        self.assertEqual(closure_latency(dict(exchange_exit_at=100.25,closed_observed_at=103)),2.75)
        self.assertIsNone(closure_latency(dict(closed_observed_at=103)))
        self.assertIsNone(closure_latency(dict(exchange_exit_at=104,closed_observed_at=103)))
    def test_reentry_wait_includes_failed_intermediate_scan(self):
        m=LifecycleMetrics()
        m.observe(dict(status="flat_attribution_unverified",lifecycle="flat_attribution_unverified"),started=1,finished=2)
        self.assertTrue(m.observe(dict(status="broker_read_retry"),started=3,finished=4)["reentry_pending"])
        r=m.observe(dict(status="boundary_already_used",family_evaluations=[]),started=5,finished=6)
        self.assertEqual(r["reentry_evaluation_seconds"],4)
        self.assertEqual(r["rejection_counts"],{"boundary_already_used":1})
    def test_bounded_reasons(self):
        m=LifecycleMetrics()
        for i in range(100):m.observe(dict(status=str(i),family_evaluations=[]),started=0,finished=1)
        self.assertEqual(m.reasons,{"other":100})
    def test_invalid_clock(self):
        self.assertIsNone(elapsed(float("nan"),1))
        self.assertIsNone(elapsed(2,1))
