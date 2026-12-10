"""Test-receipt regressions. Synthetic results, no broker or live service access."""
import json
import unittest
from types import SimpleNamespace
from admin_operation_worker import summarize_test_execution, _TEST_REPORT_MARKER


class TestExecutionReceiptTests(unittest.TestCase):
    def result(self, exit_code=0, **updates):
        counts = dict(tests_run=10, failures=0, errors=0, skipped=1,
                      expected_failures=0, unexpected_successes=0)
        counts.update(updates)
        return SimpleNamespace(returncode=exit_code,
            stdout=b"unrelated output\n"+_TEST_REPORT_MARKER+json.dumps(counts).encode()+b"\n")

    def test_success_is_source_bound_and_does_not_expose_output(self):
        report = summarize_test_execution("admin", "a"*40, self.result())
        self.assertEqual(report["status"], "succeeded")
        self.assertEqual(report["source_commit"], "a"*40)
        self.assertEqual(report["counts"]["tests_run"], 10)
        self.assertNotIn("unrelated output", str(report))

    def test_failed_exit_cannot_pass(self):
        self.assertEqual(summarize_test_execution("admin", "a"*40, self.result(1))["status"], "failed")

    def test_failures_cannot_pass_even_with_zero_exit(self):
        self.assertEqual(summarize_test_execution("admin", "a"*40, self.result(failures=1))["status"], "failed")

    def test_all_skipped_is_not_a_pass(self):
        self.assertEqual(summarize_test_execution("admin", "a"*40, self.result(skipped=10))["status"], "failed")

    def test_empty_suite_is_not_a_pass(self):
        self.assertEqual(summarize_test_execution("admin", "a"*40, self.result(tests_run=0, skipped=0))["status"], "failed")

    def test_duplicate_marker_fails_closed(self):
        result = self.result()
        result.stdout += result.stdout
        report = summarize_test_execution("admin", "a"*40, result)
        self.assertFalse(report["test_report_validated"])
        self.assertEqual(report["status"], "failed")

    def test_malformed_counters_fail_closed(self):
        for counts in ({"tests_run": True}, {"tests_run": -1}, {"tests_run": 10, "skipped": 11}):
            report = summarize_test_execution("admin", "a"*40, self.result(**counts))
            self.assertFalse(report["test_report_validated"])
            self.assertEqual(report["status"], "failed")


if __name__ == "__main__":
    unittest.main()
