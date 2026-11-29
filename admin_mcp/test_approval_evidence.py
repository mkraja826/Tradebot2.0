import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from approval_evidence import record
from approval_evidenced_executor import dry_run

class EvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"evidence.sqlite"
        self.db=sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.args=("a"*64,"b"*64,"c"*40)
    def test_durable(self):
        self.assertEqual(record(self.db,1001,1001,*self.args),self.args[0])
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT * FROM evidence").fetchone(),self.args)
    def test_wrong_peer(self):
        with self.assertRaises(PermissionError): record(self.db,1002,1001,*self.args)
    def test_duplicate(self):
        record(self.db,1001,1001,*self.args)
        with self.assertRaises(sqlite3.IntegrityError): record(self.db,1001,1001,*self.args)
    def test_failure_consumes_claim_without_outcome(self):
        with patch("approval_execution.claim") as claim,patch("approval_execution.record_outcome") as outcome:
            with self.assertRaises(RuntimeError): dry_run(None,{},"operator",*self.args,lambda *a:None)
            claim.assert_called_once()
            outcome.assert_not_called()
    def test_success(self):
        with patch("approval_execution.claim"),patch("approval_execution.record_outcome") as outcome:
            result=dry_run(None,{},"operator",*self.args,lambda *a:record(self.db,1001,1001,*a))
            self.assertFalse(result["executed"])
            outcome.assert_called_once()
