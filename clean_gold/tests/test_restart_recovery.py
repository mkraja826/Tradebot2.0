import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from clean_gold.execution_ledger import ExecutionLedger


class RestartRecoveryTests(unittest.TestCase):

    def test_persistent_uncertain_order(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "orders.sqlite"
            ledger = ExecutionLedger(path)
            day = date(2026, 12, 23)
            cid = "cg-20261223"

            self.assertEqual(ledger.unresolved(), [])
            self.assertTrue(ledger.reserve(
                day, {"client_order_id": cid}
            ))
            self.assertTrue(ledger.claim(cid))

            restarted = ExecutionLedger(path)

            self.assertEqual(
                restarted.unresolved()[0]["state"],
                "uncertain"
            )
            self.assertFalse(restarted.claim(cid))

    def test_multiple_day_recovery(self):
        with TemporaryDirectory() as tmp:
            ledger = ExecutionLedger(
                Path(tmp) / "orders.sqlite"
            )

            for day in (21, 22, 23):
                d = date(2026, 12, day)
                cid = "cg-" + d.strftime("%Y%m%d")
                self.assertTrue(ledger.reserve(
                    d, {"client_order_id": cid}
                ))

            self.assertEqual(len(ledger.unresolved()), 3)


if __name__ == "__main__":
    unittest.main()
