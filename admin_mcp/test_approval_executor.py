import unittest
import sqlite3
import tempfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import approval_executor as x
import approval_execution as e
import test_approval_crypto as crypto

class ExecutorTests(unittest.TestCase):
    def setUp(self):
        self.fixture=crypto.CryptoTests("test_valid")
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.db=self.fixture.db
        e.initialize(self.db)
        self.args=(self.fixture.policy,"alice",self.fixture.rid,self.fixture.fp,"a"*40)

    def approve(self):
        self.fixture.complete()

    def run_dry(self):
        return x.dry_run(self.db,*self.args)

    def test_unapproved(self):
        with self.assertRaises(PermissionError): self.run_dry()

    def test_real_approval_and_replay(self):
        self.approve()
        self.assertFalse(self.run_dry()["executed"])
        self.assertEqual(self.db.execute("SELECT event FROM execution_audit ORDER BY event_id").fetchall(),[("claimed",),("dry_run_completed",)])
        with self.assertRaises(PermissionError): self.run_dry()

    def test_wrong_commit(self):
        self.approve()
        with self.assertRaises(PermissionError): x.dry_run(self.db,*self.args[:-1],"b"*40)

    def test_revocation(self):
        self.approve()
        self.db.execute("DELETE FROM credentials")
        self.db.commit()
        with self.assertRaises(PermissionError): self.run_dry()

    def test_crash_consumes_claim(self):
        self.approve()
        with patch.object(e,"record_outcome",side_effect=RuntimeError("simulated crash")):
            with self.assertRaises(RuntimeError): self.run_dry()
        with self.assertRaises(PermissionError): self.run_dry()
        self.assertEqual(self.db.execute("SELECT event FROM execution_audit").fetchall(),[("claimed",)])

    def test_concurrent_claim(self):
        self.approve()
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"isolated.sqlite"
            with sqlite3.connect(path) as target: self.db.backup(target)
            def attempt(_):
                db=sqlite3.connect(path,timeout=10)
                try:
                    x.dry_run(db,*self.args)
                    return True
                except PermissionError: return False
                finally: db.close()
            with ThreadPoolExecutor(max_workers=4) as pool:
                self.assertEqual(sum(pool.map(attempt,range(4))),1)
            with sqlite3.connect(path) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM execution_claims").fetchone()[0],1)


