import unittest
from unittest.mock import Mock
from clean_gold.runtime_recovery import RuntimeRecovery

class RuntimeRecoveryTests(unittest.TestCase):

    def setUp(self):
        self.ledger = Mock()
        self.execution = Mock()
        self.runtime = RuntimeRecovery(
            self.ledger, self.execution
        )

    def row(self, state):
        self.ledger.unresolved.return_value = [
            {"client_id": "cg-20261223", "state": state}
        ]

    def test_empty(self):
        self.ledger.unresolved.return_value = []
        self.assertEqual(self.runtime.reconcile(), [])

    def test_reserved(self):
        self.row("reserved")
        result = self.runtime.reconcile()
        self.assertEqual(
            result[0]["status"], "reserved_unresolved"
        )
        self.execution.recover.assert_not_called()

    def test_observed(self):
        self.row("uncertain")
        self.execution.recover.return_value = object()
        result = self.runtime.reconcile()
        self.assertEqual(result[0]["status"], "observed")
        self.execution.recover.assert_called_once_with(
            "cg-20261223"
        )

    def test_unresolved(self):
        self.row("pending")
        self.execution.recover.return_value = None
        result = self.runtime.reconcile()
        self.assertEqual(result[0]["status"], "unresolved")

    def test_network_failure(self):
        self.row("uncertain")
        self.execution.recover.side_effect = TimeoutError()
        result = self.runtime.reconcile()
        self.assertEqual(
            result[0]["status"], "recovery_failed"
        )

    def tearDown(self):
        self.execution.submit.assert_not_called()

if __name__ == "__main__":
    unittest.main()
