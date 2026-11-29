"""Portable ledger boundary tests. These rows are fixtures, not passkey proof."""
import sqlite3
import unittest
from unittest import mock
import time
import approval_intent as intent
import approval_execution as execution


class FirstIntentTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        intent.initialize(self.db)
        execution.initialize(self.db)
        self.db.executescript("""
            CREATE TABLE credentials(id BLOB PRIMARY KEY, operator TEXT);
            CREATE TABLE recorded_approvals(request_id TEXT, operator TEXT,
                fingerprint TEXT, credential_id BLOB, approved_at INTEGER);
        """)
        self.policy = {"operators": ["alice"], "allowed_actions": ["initialize_admin"]}
        self.params = {"root": intent.VM_ROOT, "commit_sha": "a" * 40}
        self.rid, self.fp = intent.create(self.db, self.policy, "alice", "initialize_admin", self.params)

    def claim(self, **overrides):
        args = dict(activation_root=intent.VM_ROOT)
        args.update(overrides)
        return execution.claim(self.db, self.policy, "alice", self.rid, self.fp, "a" * 40, **args)

    def approve_fixture(self):
        self.db.execute("INSERT INTO credentials VALUES (?,?)", (b"fixture", "alice"))
        self.db.execute("INSERT INTO recorded_approvals VALUES (?,?,?,?,?)",
                        (self.rid, "alice", self.fp, b"fixture", int(time.time())))
        self.db.commit()

    def test_exact_vm_scope(self):
        value, fp = intent.load(self.db, self.rid, "alice")
        self.assertEqual((value["environment"], value["mode"], value["parameters"], fp),
                         (intent.VM_ENV, "activation", self.params, self.fp))

    def test_missing_approval(self):
        with self.assertRaises(PermissionError): self.claim()
        self.assertEqual(self.db.execute("SELECT count(*) FROM execution_claims").fetchone()[0], 0)

    def test_single_use(self):
        self.approve_fixture()
        self.assertEqual(self.claim()["status"], "claimed")
        with self.assertRaises(PermissionError): self.claim()

    def test_wrong_root_or_source(self):
        self.approve_fixture()
        for change in (dict(activation_root="/tmp/test"), dict(source="b" * 40)):
            with self.subTest(change=change), self.assertRaises(PermissionError): self.claim(**change)

    def test_wrong_fingerprint(self):
        self.approve_fixture()
        self.fp = "0" * 64
        with self.assertRaises(PermissionError): self.claim()

    def test_expired_intent(self):
        self.approve_fixture()
        with mock.patch.object(intent.time, "time", return_value=int(time.time()) + intent.TTL + 1):
            with self.assertRaises(ValueError): self.claim()

    def test_policy_required(self):
        self.approve_fixture()
        self.policy["allowed_actions"] = []
        with self.assertRaises(PermissionError): self.claim()

    def test_no_isolated_or_source_parameters(self):
        for params in (dict(self.params, root="/tmp/test"), dict(self.params, from_commit="b" * 40)):
            with self.subTest(params=params), self.assertRaises(ValueError):
                intent.create(self.db, self.policy, "alice", "initialize_admin", params)


if __name__ == "__main__":
    unittest.main()
