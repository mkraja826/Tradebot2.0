"""Isolated approval regression tests; mocked cryptography is not a real passkey test."""
import sqlite3
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import approval_intent as i
import approval_webauthn as w
import approval_execution as e

class ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE credentials(id BLOB PRIMARY KEY,operator TEXT,public_key BLOB,sign_count INTEGER)")
        i.initialize(self.db)
        w.initialize(self.db)
        e.initialize(self.db)
        self.policy={"operators":["alice"],"allowed_actions":["deploy_version"],"rp_id":"tradingbot.micirql.com","origin":"https://tradingbot.micirql.com"}
        self.sha="a"*40
        self.db.execute("INSERT INTO credentials VALUES (?,?,?,?)",(b"id","alice",b"key",0))
        self.db.commit()
        self.rid,self.fp=i.create(self.db,self.policy,"alice","deploy_version",{"commit_sha":self.sha})

    def options(self):
        return w.options(self.db,self.policy,"alice",self.rid,self.fp)

    def complete(self,opts):
        with patch.object(w,"parse_authentication_credential_json",return_value=SimpleNamespace(raw_id=b"id")), patch.object(w,"verify_authentication_response",return_value=SimpleNamespace(credential_id=b"id",new_sign_count=1)) as verify:
            result=w.complete(self.db,self.policy,"alice",self.rid,self.fp,opts["challenge"],{})
            self.assertTrue(verify.call_args.kwargs["require_user_verification"])
            self.assertEqual(verify.call_args.kwargs["expected_origin"],self.policy["origin"])
            self.assertEqual(verify.call_args.kwargs["expected_rp_id"],self.policy["rp_id"])
            return result

    def claim(self,sha=None):
        return e.claim(self.db,self.policy,"alice",self.rid,self.fp,sha or self.sha)

    def test_unapproved(self):
        with self.assertRaises(PermissionError): self.claim()

    def test_success_and_replay(self):
        opts=self.options()
        self.assertEqual(self.complete(opts)["status"],"approved")
        with self.assertRaises(PermissionError): self.complete(opts)
        self.assertEqual(self.claim()["status"],"claimed")
        with self.assertRaises(PermissionError): self.claim()
        e.record_outcome(self.db,self.rid,"succeeded")
        with self.assertRaises(ValueError): e.record_outcome(self.db,self.rid,"failed")
        self.assertEqual(self.db.execute("SELECT event FROM execution_audit ORDER BY event_id").fetchall(),[("claimed",),("succeeded",)])

    def test_wrong_target(self):
        self.complete(self.options())
        with self.assertRaises(PermissionError): self.claim("b"*40)

    def test_wrong_fingerprint(self):
        with self.assertRaises(ValueError): w.options(self.db,self.policy,"alice",self.rid,"0"*64)

    def test_revoked_credential(self):
        self.complete(self.options())
        self.db.execute("DELETE FROM credentials")
        self.db.commit()
        with self.assertRaises(PermissionError): self.claim()

    def test_expired_challenge(self):
        opts=self.options()
        self.db.execute("UPDATE approval_assertions SET expires=0")
        self.db.commit()
        with self.assertRaises(ValueError): self.complete(opts)

    def test_replaced_challenge(self):
        old=self.options()
        self.options()
        with self.assertRaises(ValueError): self.complete(old)

    def test_bad_signature_rollback(self):
        opts=self.options()
        with patch.object(w,"parse_authentication_credential_json",return_value=SimpleNamespace(raw_id=b"id")), patch.object(w,"verify_authentication_response",side_effect=ValueError("bad signature")):
            with self.assertRaises(ValueError): w.complete(self.db,self.policy,"alice",self.rid,self.fp,opts["challenge"],{})
        self.assertEqual(self.db.execute("SELECT count(*) FROM recorded_approvals").fetchone()[0],0)
        self.assertEqual(self.db.execute("SELECT sign_count FROM credentials").fetchone()[0],0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM approval_assertions").fetchone()[0],1)

    def test_policy_revoked(self):
        self.complete(self.options())
        self.policy["allowed_actions"]=[]
        with self.assertRaises(PermissionError): self.claim()

    def test_expired_intent(self):
        self.complete(self.options())
        expiry=self.db.execute("SELECT expires FROM admin_intents").fetchone()[0]
        with patch.object(i.time,"time",return_value=expiry):
            with self.assertRaises(ValueError): self.claim()

if __name__=="__main__":
    unittest.main()
