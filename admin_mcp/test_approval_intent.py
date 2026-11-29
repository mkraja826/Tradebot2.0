import sqlite3
import unittest
from unittest.mock import patch
import approval_intent as a

class IntentTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        a.initialize(self.db)
        self.policy = {"operators": ["alice"], "allowed_actions": ["deploy_version"]}
        self.params = {"commit_sha": "a"*40}

    def create(self):
        return a.create(self.db, self.policy, "alice", "deploy_version", self.params)

    def test_roundtrip(self):
        rid, fp = self.create()
        intent, actual = a.load(self.db, rid, "alice")
        self.assertEqual(fp, actual)
        self.assertEqual(intent["parameters"], self.params)

    def test_unique(self):
        self.assertNotEqual(self.create(), self.create())

    def test_wrong_operator(self):
        rid, _ = self.create()
        with self.assertRaises(ValueError):
            a.load(self.db, rid, "bob")

    def test_expiry(self):
        with patch.object(a.time, "time", return_value=1000):
            rid, _ = self.create()
        with patch.object(a.time, "time", return_value=1300):
            with self.assertRaises(ValueError):
                a.load(self.db, rid, "alice")

    def test_tamper(self):
        rid, _ = self.create()
        self.db.execute("UPDATE admin_intents SET payload=replace(payload,?,?)",
                        ("a"*40, "b"*40))
        with self.assertRaises(ValueError):
            a.load(self.db, rid, "alice")

    def test_invalid_commit(self):
        self.params = {"commit_sha": "main"}
        with self.assertRaises(ValueError):
            self.create()

    def test_extra_parameter(self):
        self.params["force"] = True
        with self.assertRaises(ValueError):
            self.create()

    def test_denied_action(self):
        with self.assertRaises(ValueError):
            a.create(self.db, self.policy, "alice", "restart_service", {})

    def test_denied_operator(self):
        with self.assertRaises(ValueError):
            a.create(self.db, self.policy, "bob", "deploy_version", self.params)

if __name__ == "__main__":
    unittest.main()
