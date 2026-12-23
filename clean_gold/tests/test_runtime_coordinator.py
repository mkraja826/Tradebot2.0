import unittest
from datetime import datetime, timezone
from unittest.mock import Mock
from clean_gold.runtime_coordinator import RuntimeCoordinator

class RuntimeCoordinatorTests(unittest.TestCase):

    def setUp(self):
        self.scheduler = Mock()
        self.recovery = Mock()
        self.runtime = RuntimeCoordinator(
            self.scheduler, self.recovery
        )
        self.now = datetime.now(timezone.utc)
        self.recovery.reconcile.return_value = []
        self.scheduler.tick.return_value = {
            "status": "planned"
        }

    def test_normal_cycle(self):
        result = self.runtime.tick(self.now)
        self.assertEqual(result["status"], "observed")
        self.assertEqual(result["execution_effect"], "none")
        self.scheduler.tick.assert_called_once_with(self.now)

    def test_recovery_before_scan(self):
        calls = Mock()
        calls.attach_mock(self.recovery, "recovery")
        calls.attach_mock(self.scheduler, "scheduler")
        self.runtime.tick(self.now)
        self.assertEqual(
            calls.mock_calls[0][0], "recovery.reconcile"
        )
        self.assertEqual(
            calls.mock_calls[1][0], "scheduler.tick"
        )

    def test_unresolved_order(self):
        self.recovery.reconcile.return_value = [
            {"status": "unresolved"}
        ]
        result = self.runtime.tick(self.now)
        self.assertEqual(
            result["recovery"][0]["status"], "unresolved"
        )
        self.assertEqual(result["execution_effect"], "none")

    def test_recovery_failure(self):
        self.recovery.reconcile.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.runtime.tick(self.now)
        self.scheduler.tick.assert_not_called()

    def test_scheduler_failure(self):
        self.scheduler.tick.side_effect = RuntimeError()
        with self.assertRaises(RuntimeError):
            self.runtime.tick(self.now)
        self.recovery.reconcile.assert_called_once()

if __name__ == "__main__":
    unittest.main()
