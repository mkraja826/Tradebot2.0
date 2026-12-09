"""Disposable ledger fixtures for the claim/journal crash boundary."""
import sqlite3
import unittest
from contextlib import closing
from consolidated_host_installer import recover_claim_state
from approval_execution import initialize

RID="a"*64
FP="b"*64
TARGET="c"*40
REVIEW={"target":TARGET}
JOURNAL={"fingerprint":FP,"phase":"requested"}

class ClaimRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        initialize(self.db)

    def claim(self,fp=FP,operator="owner",target=TARGET):
        self.db.execute("INSERT INTO execution_claims VALUES (?,?,?,?,?)",
                        (RID,fp,operator,target,1))
        self.db.execute("INSERT INTO execution_audit(request_id,event,at) VALUES (?,?,?)",
                        (RID,"claimed",1))
        self.db.commit()

    def test_requested_without_claim_denied(self):
        with self.assertRaises(PermissionError):
            recover_claim_state(self.db,RID,REVIEW,JOURNAL,"owner")

    def test_durable_matching_claim_recoverable_before_journal_fsync(self):
        self.claim()
        self.assertTrue(recover_claim_state(self.db,RID,REVIEW,JOURNAL,"owner"))

    def test_wrong_binding_denied(self):
        self.claim(fp="d"*64)
        with self.assertRaises(PermissionError):
            recover_claim_state(self.db,RID,REVIEW,JOURNAL,"owner")

    def test_terminal_success_requires_review(self):
        self.claim()
        self.db.execute("INSERT INTO execution_audit(request_id,event,at) VALUES (?,?,?)",
                        (RID,"succeeded",2))
        self.db.commit()
        with self.assertRaises(PermissionError):
            recover_claim_state(self.db,RID,REVIEW,JOURNAL,"owner")

    def test_unknown_claim_recoverable(self):
        self.claim()
        self.db.execute("INSERT INTO execution_audit(request_id,event,at) VALUES (?,?,?)",
                        (RID,"unknown",2))
        self.db.commit()
        self.assertTrue(recover_claim_state(self.db,RID,REVIEW,JOURNAL,"owner"))
