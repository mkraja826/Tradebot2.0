"""Offline deterministic tests; no exchange, environment or filesystem access."""
import unittest
from btc_v2_research.broker_read_recovery import ReadRecovery


class BrokerReadRecoveryTests(unittest.TestCase):
    def test_503_backoff(self):
        s = ReadRecovery().failed(100, status=503)
        self.assertEqual((s.state, s.retry_at), ("degraded", 105))
        self.assertFalse(s.read_due(104))
        self.assertTrue(s.read_due(105))

    def test_bounded_exponential_delay(self):
        s = ReadRecovery()
        now = 0
        delays = []
        for _ in range(8):
            s = s.failed(now, status=503)
            delays.append(s.retry_at - now)
            now = s.retry_at
        self.assertEqual(delays, [5, 10, 20, 40, 80, 120, 120, 120])

    def test_server_retry_after_not_shortened(self):
        s = ReadRecovery().failed(10, status=429, retry_after=300)
        self.assertEqual(s.retry_at, 310)

    def test_auth_and_unknown_errors_require_review(self):
        for status in (400, 401, 403, 404, 422, None):
            s = ReadRecovery().failed(10, status=status)
            self.assertFalse(s.read_due(10000))
            self.assertEqual(s.probe_succeeded(10000), s)
            self.assertEqual(s.failed(10000, status=503).state, "operator_review")

    def test_network_error(self):
        self.assertEqual(ReadRecovery().failed(0, network_error=True).state, "degraded")

    def test_probe_before_due_is_ignored(self):
        s = ReadRecovery().failed(10, status=503)
        self.assertEqual(s.probe_succeeded(14), s)

    def test_partial_recovery_cannot_clear(self):
        s = ReadRecovery().failed(10, status=503).probe_succeeded(15)
        self.assertEqual(s.state, "reconciling")
        for field in ("identity", "positions", "orders", "history", "protection"):
            flags = dict.fromkeys(("identity", "positions", "orders", "history", "protection"), True)
            flags[field] = False
            self.assertEqual(s.reconciled(15, **flags).state, "reconciling")
            flags[field] = 1
            self.assertEqual(s.reconciled(15, **flags).state, "reconciling")

    def test_verified_recovery_resets_failure_count(self):
        s = ReadRecovery().failed(10, status=503).probe_succeeded(15)
        s = s.reconciled(15, identity=True, positions=True, orders=True, history=True, protection=True)
        self.assertEqual((s.state, s.failures), ("observed_recovered", 0))
        self.assertEqual(s.failed(16, status=503).retry_at, 21)

    def test_reconciliation_without_probe_is_ignored(self):
        s = ReadRecovery().failed(10, status=503)
        self.assertEqual(s.reconciled(15, identity=True, positions=True, orders=True, history=True, protection=True), s)

    def test_invalid_observations(self):
        s = ReadRecovery().failed(10, status=503)
        for now in (9, float("nan"), float("inf"), True):
            with self.assertRaises(ValueError):
                s.read_due(now)
        for status in (True, 200, "503"):
            with self.assertRaises(ValueError):
                s.failed(11, status=status)
        for delay in (-1, float("nan"), True):
            with self.assertRaises(ValueError):
                s.failed(11, status=503, retry_after=delay)

    def test_independent_account_instances(self):
        btc, gold = ReadRecovery(), ReadRecovery()
        btc = btc.failed(10, status=503)
        self.assertEqual(gold.state, "unverified")
        self.assertTrue(gold.read_due(10))
        self.assertFalse(btc.read_due(10))


if __name__ == "__main__":
    unittest.main()
