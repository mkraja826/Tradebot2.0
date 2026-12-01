import concurrent.futures
from pathlib import Path
import sqlite3
import tempfile
import unittest
from shell_ledger import Ledger


class ShellLedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)/'jobs.sqlite'
        self.ledger = Ledger(self.path,clock=lambda:123)
        self.ledger.initialize()

    def claim(self, job='a'*32):
        return self.ledger.claim(job,'b'*64,'c'*64,'owner','d'*64,'root','e'*64)

    def test_dispatch_is_not_execution_completion(self):
        row=self.claim()
        self.assertEqual(row['status'],'queued')
        self.assertFalse(row['completion_verified'])
        self.assertIsNone(row['exit_code'])
        self.ledger.start('a'*32,'owner','d'*64)
        row=self.ledger.finish('a'*32,'owner','failed',7,'process_exit')
        self.assertTrue(row['completion_verified'])
        self.assertEqual(row['exit_code'],7)
        reopened=Ledger(self.path)
        self.assertEqual(reopened.status('a'*32,'owner'),row)

    def test_concurrent_claim_and_replay_denied(self):
        def attempt(_):
            try: self.claim(); return True
            except sqlite3.IntegrityError: return False
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(sum(pool.map(attempt,range(8))),1)
        with self.assertRaises(sqlite3.IntegrityError): self.claim('f'*32)

    def test_cancel_prevents_late_start_and_terminal_rewrite(self):
        self.claim()
        self.ledger.request_cancel('a'*32,'owner','d'*64)
        with self.assertRaises(PermissionError): self.ledger.start('a'*32,'owner','d'*64)
        self.ledger.finish('a'*32,'owner','cancelled',reason='owner_cancelled')
        with self.assertRaises(PermissionError): self.ledger.finish('a'*32,'owner','succeeded',0)

    def test_unknown_does_not_allow_retry_or_claim_success(self):
        self.claim()
        row=self.ledger.finish('a'*32,'owner','unknown',reason='dispatch_unconfirmed')
        self.assertFalse(row['completion_verified'])
        self.assertEqual(row['execution_effect'],'unknown')
        with self.assertRaises(PermissionError): self.ledger.start('a'*32,'owner','d'*64)

    def test_owner_and_spec_binding(self):
        self.claim()
        with self.assertRaises(PermissionError): self.ledger.status('a'*32,'other')
        with self.assertRaises(PermissionError): self.ledger.start('a'*32,'owner','f'*64)
        self.assertEqual(self.ledger.history('other')['records'],[])
        with self.assertRaises(ValueError): self.ledger.finish('a'*32,'owner','succeeded',7)


if __name__=='__main__': unittest.main()
