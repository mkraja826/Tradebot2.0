import sqlite3
import unittest
import json
import approval_execution
import approval_audit_export as audit

class AuditExportTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        approval_execution.initialize(self.db)
    def test_deterministic(self):
        self.assertEqual(audit.snapshot(self.db),audit.snapshot(self.db))
    def test_interrupted_claim_visible(self):
        self.db.execute("INSERT INTO execution_claims VALUES (?,?,?,?,?)",("a","b","alice","c",1))
        self.db.execute("INSERT INTO execution_audit(request_id,event,at) VALUES (?,?,?)",("a","claimed",1))
        self.db.commit()
        data,digest=audit.snapshot(self.db)
        self.assertEqual(json.loads(data)["events"][0][2],"claimed")
        approval_execution.record_outcome(self.db,"a","dry_run_completed")
        self.assertNotEqual(digest,audit.snapshot(self.db)[1])
    def test_reject_active_transaction(self):
        self.db.execute("BEGIN")
        with self.assertRaises(RuntimeError): audit.snapshot(self.db)
