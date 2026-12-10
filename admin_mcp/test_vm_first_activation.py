"""Linux controller tests: real signatures, assertions, ledger and file locking.

Temporary release paths substitute for root-provisioned paths; installed-host
acceptance separately exercises the actual systemd identities and permissions.
"""
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest import mock


@unittest.skipUnless(os.name == "posix", "controller requires Linux flock and Unix credentials")
class FirstActivationTests(unittest.TestCase):
    def setUp(self):
        import hashlib
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        import approval_execution
        import approval_intent
        import test_approval_crypto
        import vm_control
        import vm_release
        self.control, self.release, self.intent = vm_control, vm_release, approval_intent
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.root, self.releases, self.keys = base / "control", base / "releases", base / "keys"
        self.bootstrap, self.runtime = base / "bootstrap", base / "runtime-candidates"
        for path in (self.root, self.releases, self.keys, self.bootstrap, self.runtime): path.mkdir()
        # V2 connector-only activation keeps its independently installed V2
        # bootstrap. Never let a fixture read the real host's bootstrap marker.
        (self.bootstrap / "BUILD-REVISION.json").write_text(json.dumps(
            {"commit": "c" * 40, "source": "committed_git_objects"}))
        for module, field, value in ((vm_release, "ROOT", self.root),
                                     (vm_release, "RELEASES", self.releases),
                                     (vm_release, "KEYS", self.keys),
                                     (vm_release, "BOOTSTRAP", self.bootstrap),
                                     (vm_release, "RUNTIME_CANDIDATES", self.runtime),
                                     (approval_intent, "VM_ROOT", str(self.root))):
            patch = mock.patch.object(module, field, value)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(vm_release, "trusted", side_effect=lambda path: path)
        patch.start()
        self.addCleanup(patch.stop)
        key = Ed25519PrivateKey.generate()
        (self.keys / "release.pub").write_bytes(key.public_key().public_bytes_raw())
        for seq, commit in enumerate(("a" * 40, "b" * 40), 1):
            directory = self.releases / commit
            directory.mkdir()
            payload = b"signed test payload " + commit.encode()
            (directory / "connector.pyz").write_bytes(payload)
            raw = json.dumps(dict(commit=commit, sequence=seq, sha256=hashlib.sha256(payload).hexdigest())).encode()
            (directory / "manifest.json").write_bytes(raw)
            (directory / "manifest.sig").write_bytes(key.sign(vm_release.DOMAIN + raw))
        self.fixture = test_approval_crypto.CryptoTests("test_valid")
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.policy = self.fixture.policy
        self.policy["allowed_actions"] = ["initialize_admin", "upgrade_admin", "rollback_version"]
        self.dbpath = base / "approvals.sqlite"
        with sqlite3.connect(self.dbpath) as db:
            self.fixture.db.backup(db)
            approval_execution.initialize(db)
        self.connect = lambda: sqlite3.connect(self.dbpath)
        self.manager = vm_control.Controller(self.policy, "alice", self.connect, None)
        self.target = "a" * 40

    def request(self):
        return self.manager.request("initialize_admin", self.target)

    def approve(self, request, count=1):
        import approval_webauthn as webauthn
        with self.connect() as db:
            self.fixture.opts = webauthn.options(db, self.policy, "alice", request["request_id"], request["fingerprint"])
            webauthn.complete(db, self.policy, "alice", request["request_id"], request["fingerprint"],
                              self.fixture.opts["challenge"], self.fixture.assertion(count=count))

    def execute(self, request, action="initialize_admin"):
        return self.manager.execute(request["request_id"], request["fingerprint"], action)

    def test_first_activation_requires_real_approval_and_rejects_replay(self):
        request = self.request()
        with self.assertRaises(PermissionError): self.execute(request)
        self.assertIsNone(self.release.installed())
        self.approve(request)
        with mock.patch.object(self.control, "serving_revision", return_value=self.target):
            self.assertEqual(self.execute(request)["status"], "succeeded")
            self.assertTrue(self.manager.status(self.target)["healthy"])
        self.assertEqual(self.release.active(), self.target)
        with self.assertRaises(PermissionError): self.execute(request)
        with self.assertRaises(ValueError): self.request()

    def test_missing_bootstrap_marker_is_unhealthy_even_if_connector_answers(self):
        request = self.request()
        self.approve(request)
        with mock.patch.object(self.control, "serving_revision", return_value=self.target):
            self.execute(request)
            (self.bootstrap / "BUILD-REVISION.json").unlink()
            self.assertFalse(self.manager.status(self.target)["healthy"])

    def test_corrupt_signature_or_payload_cannot_activate(self):
        from cryptography.exceptions import InvalidSignature
        request = self.request()
        self.approve(request)
        signature = self.releases / self.target / "manifest.sig"
        signature.write_bytes(b"x" * 64)
        with self.assertRaises(InvalidSignature): self.execute(request)
        self.assertIsNone(self.release.installed())

    def test_concurrent_first_requests_cannot_replace_installed_revision(self):
        first, second = self.request(), self.request()
        self.approve(first)
        self.approve(second, count=2)
        with mock.patch.object(self.control, "serving_revision", return_value=self.target): self.execute(first)
        with self.assertRaises(PermissionError): self.execute(second)

    def test_failed_health_preserves_revision_and_consumed_claim(self):
        request = self.request()
        self.approve(request)
        with mock.patch.object(self.control, "serving_revision", side_effect=OSError("offline")):
            with self.assertRaises(OSError): self.execute(request)
            self.assertFalse(self.manager.status(self.target)["healthy"])
        self.assertEqual(self.release.active(), self.target)
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT event FROM execution_audit WHERE request_id=? ORDER BY event_id",
                                       (request["request_id"],)).fetchall(), [("claimed",), ("unknown",)])
        with self.assertRaises(PermissionError): self.execute(request)

    def test_interrupted_replace_requires_new_approval(self):
        request = self.request()
        self.approve(request)
        with mock.patch.object(self.control.os, "replace", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError): self.execute(request)
        self.assertIsNone(self.release.installed())
        with self.assertRaises(PermissionError): self.execute(request)
        fresh = self.request()
        self.approve(fresh, count=2)
        with mock.patch.object(self.control, "serving_revision", return_value=self.target):
            self.assertEqual(self.execute(fresh)["status"], "succeeded")

    def test_corrupt_current_is_not_first_install(self):
        (self.root / "current").write_text("corrupt")
        with self.assertRaises(ValueError): self.request()

    def test_dangling_current_is_not_first_install(self):
        (self.root / "current").symlink_to(self.root / "missing")
        with self.assertRaises(FileNotFoundError): self.request()

    def test_upgrade_after_first_activation(self):
        request = self.request()
        self.approve(request)
        with mock.patch.object(self.control, "serving_revision", return_value=self.target): self.execute(request)
        target = "b" * 40
        upgrade = self.manager.request("upgrade_admin", target, self.target)
        self.approve(upgrade, count=2)
        with mock.patch.object(self.control, "serving_revision", return_value=target):
            self.assertEqual(self.execute(upgrade, "upgrade_admin")["status"], "succeeded")


if __name__ == "__main__":
    unittest.main()
