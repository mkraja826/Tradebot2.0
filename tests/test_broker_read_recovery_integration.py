"""Candidate integration tests with fake GET transport and synthetic reports."""
import io
import unittest
from urllib.error import HTTPError, URLError

from btc_v2_research.demo_transport import DemoTransport
from btc_v2_research.broker_read_recovery import ReadRecoveryObserver, read_failure_fields
from btc_v2_research.admin_monitor import sanitized


class FailingOpener:
    def __init__(self, error):
        self.error = error
        self.calls = 0

    def open(self, request, timeout):
        self.calls += 1
        assert request.get_method() == "GET"
        raise self.error


def recovered_report():
    return dict(account_snapshot_status="observed", broker_journal_status="observed",
                broker_journal_current=True, engine_status="observed",
                account_identity_verified=True, parent_membership_verified=True,
                gold_main_isolation_verified=True, protection_structure_verified=True,
                execution_eligible=False)


class IntegrationTests(unittest.TestCase):
    def test_503_endpoint_and_status_without_request_material(self):
        error = HTTPError("https://example.invalid/private?opaque=secret", 503,
                          "private_message", {}, io.BytesIO(b"private_body"))
        opener = FailingOpener(error)
        transport = DemoTransport("fixture-key", "fixture-secret", opener=opener)
        with self.assertRaises(HTTPError) as caught:
            transport.get("/v2/wallet/balances")
        self.assertIs(caught.exception, error)
        self.assertEqual(opener.calls, 1)
        fields = read_failure_fields(caught.exception)
        self.assertEqual(fields, dict(broker_read_endpoint="/v2/wallet/balances",
                                      broker_read_http_status=503, broker_read_network_error=False))
        self.assertEqual(sanitized(fields), fields)

    def test_order_details_never_expose_order_id(self):
        opener = FailingOpener(URLError("private_message"))
        transport = DemoTransport("fixture-key", "fixture-secret", opener=opener)
        with self.assertRaises(URLError) as caught:
            transport.get("/v2/orders/987654321")
        self.assertEqual(read_failure_fields(caught.exception),
                         dict(broker_read_endpoint="/v2/orders/detail",
                              broker_read_http_status=None, broker_read_network_error=True))

    def test_unapproved_endpoint_and_untagged_error_ignored(self):
        error = HTTPError("https://example.invalid", 503, "private", {}, None)
        self.assertEqual(read_failure_fields(error), {})
        error.recover_read_endpoint = "/v2/orders/123"
        self.assertEqual(read_failure_fields(error), {})
        error.recover_read_endpoint = {"invalid": "type"}
        self.assertEqual(read_failure_fields(error), {})

    def test_partial_reconciliation_and_advisory_only(self):
        now = [100]
        observer = ReadRecoveryObserver(clock=lambda: now[0])
        failure = dict(broker_read_endpoint="/v2/wallet/balances",
                       broker_read_http_status=503, broker_read_network_error=False,
                       execution_eligible=False)
        out = observer.observe(failure)
        self.assertEqual(out["broker_read_retry_delay_seconds"], 5)
        self.assertEqual(out["broker_read_recovery_state"], "degraded")
        self.assertIs(out["broker_read_recovery_advisory_only"], True)
        self.assertIs(out["execution_eligible"], False)
        now[0] = 105
        partial = recovered_report()
        partial["broker_journal_current"] = False
        self.assertEqual(observer.observe(partial)["broker_read_recovery_state"], "reconciling")
        now[0] = 106
        out = observer.observe(recovered_report())
        self.assertEqual(out["broker_read_recovery_state"], "observed_recovered")
        self.assertEqual(out["broker_read_failure_count"], 0)
        self.assertIs(out["execution_eligible"], False)
        self.assertEqual(sanitized(out)["broker_read_recovery_state"], "observed_recovered")

    def test_non_read_execution_error_not_classified_as_retryable(self):
        observer = ReadRecoveryObserver(clock=lambda: 100)
        out = observer.observe(dict(engine_error_type="HTTPError", engine_status="blocked"))
        self.assertEqual(out["broker_read_recovery_state"], "unverified")
        self.assertEqual(out["broker_read_failure_count"], 0)

    def test_missing_protection_or_identity_keeps_latch(self):
        now = [100]
        observer = ReadRecoveryObserver(clock=lambda: now[0])
        observer.observe(dict(broker_read_endpoint="/v2/orders/history",
                              broker_read_http_status=503))
        now[0] = 105
        for field in ("account_identity_verified", "parent_membership_verified",
                      "gold_main_isolation_verified", "protection_structure_verified"):
            report = recovered_report()
            report[field] = False
            self.assertEqual(observer.observe(report)["broker_read_recovery_state"], "reconciling")


if __name__ == "__main__":
    unittest.main()
