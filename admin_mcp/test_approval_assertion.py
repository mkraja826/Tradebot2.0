import sqlite3
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import approval_intent as intent
import approval_assertion as assertion

class AssertionTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE credentials(id BLOB PRIMARY KEY, operator TEXT, public_key BLOB, sign_count INTEGER)")
        self.db.execute("INSERT INTO credentials VALUES (?,?,?,?)", (b"id","alice",b"key",0))
        self.db.commit()
        intent.initialize(self.db)
        assertion.initialize(self.db)
        self.policy = {"operators":["alice","bob"],"allowed_actions":["deploy_version"],
                       "rp_id":"example.com","origin":"https://example.com"}
        self.rid, self.fp = intent.create(self.db,self.policy,"alice","deploy_version",{"commit_sha":"a"*40})

    def begin(self):
        return assertion.begin(self.db,self.policy,"alice",self.rid)

    def verify(self):
        return assertion.verify(self.db,self.policy,"alice",self.rid,"{}")

    def test_challenge_replaced(self):
        self.assertNotEqual(self.begin()[1],self.begin()[1])

    def test_wrong_operator(self):
        with self.assertRaises(ValueError):
            assertion.begin(self.db,self.policy,"bob",self.rid)

    def test_missing_challenge(self):
        with self.assertRaises(ValueError):
            self.verify()

    def test_expired_challenge(self):
        self.begin()
        self.db.execute("UPDATE admin_assertion_challenges SET expires=0")
        self.db.commit()
        with self.assertRaises(ValueError):
            self.verify()

    def test_policy_revoked(self):
        self.begin()
        self.policy["allowed_actions"]=[]
        with self.assertRaises(PermissionError):
            self.verify()

    @patch.object(assertion,"parse_authentication_credential_json",return_value=SimpleNamespace(raw_id=b"id"))
    @patch.object(assertion,"verify_authentication_response",return_value=SimpleNamespace(credential_id=b"id",new_sign_count=1))
    def test_success_and_replay(self, verifier, parser):
        _, challenge, _ = self.begin()
        self.assertEqual(self.verify()[1],self.fp)
        self.assertEqual(verifier.call_args.kwargs["expected_challenge"],challenge)
        self.assertTrue(verifier.call_args.kwargs["require_user_verification"])
        self.assertEqual(verifier.call_args.kwargs["expected_origin"],self.policy["origin"])
        self.assertEqual(verifier.call_args.kwargs["expected_rp_id"],self.policy["rp_id"])
        self.assertEqual(self.db.execute("SELECT sign_count FROM credentials").fetchone()[0],1)
        with self.assertRaises(ValueError):
            self.verify()

    @patch.object(assertion,"parse_authentication_credential_json",return_value=SimpleNamespace(raw_id=b"other"))
    def test_unknown_credential(self, parser):
        self.begin()
        with self.assertRaises(PermissionError):
            self.verify()

    @patch.object(assertion,"parse_authentication_credential_json",return_value=SimpleNamespace(raw_id=b"id"))
    @patch.object(assertion,"verify_authentication_response",side_effect=ValueError("bad signature"))
    def test_failure_rolls_back(self, verifier, parser):
        self.begin()
        with self.assertRaises(ValueError):
            self.verify()
        self.assertEqual(self.db.execute("SELECT sign_count FROM credentials").fetchone()[0],0)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM admin_assertion_challenges").fetchone()[0],1)

if __name__ == "__main__":
    unittest.main()
