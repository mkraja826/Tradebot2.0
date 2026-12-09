"""Real temporary-file and SQLite transaction tests using synthetic signatures."""
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.exceptions import InvalidSignature
import consolidated_package as package
from build_release_package import archive
from consolidated_rehearsal import Rehearsal


class RehearsalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.key = Ed25519PrivateKey.generate()
        self.env = Rehearsal(self.key.public_key().public_bytes_raw())
        self.addCleanup(self.env.__exit__, None, None, None)
        self.old = "a"*40
        self.new = "b"*40
        self.one = self.bundle(self.old, 1)
        self.two = self.bundle(self.new, 2)

    def bundle(self, commit, sequence, key=None):
        root = Path(tempfile.mkdtemp(dir=self.tmp.name))
        files = {name: b"fixture\n" for name in package.REQUIRED_BOOTSTRAP}
        for name in package.CONNECTOR_MEMBERS:
            files.setdefault("vm_connector.py" if name == "__main__.py" else name, b"fixture\n")
        files["BUILD-REVISION.json"] = json.dumps(
            {"commit": commit, "source": "committed_git_objects"}).encode()
        with zipfile.ZipFile(root/"connector.pyz", "w") as z:
            for name in sorted(package.CONNECTOR_MEMBERS):
                z.writestr(name, files["vm_connector.py" if name == "__main__.py" else name])
        (root/"manifest.json").write_bytes(package._canonical({
            "commit":commit,"sequence":sequence,"sha256":package._sha((root/"connector.pyz").read_bytes())}))
        archive(root/"bootstrap.tar.gz", files)
        artifacts = {}
        for name in package.ARTIFACTS:
            raw = (root/name).read_bytes()
            artifacts[name] = {"bytes":len(raw),"sha256":package._sha(raw)}
        raw = package._canonical({"version":3,"commit":commit,"sequence":sequence,
            "scope":"offline_admin_candidate","artifacts":artifacts})
        (root/package.ENVELOPE).write_bytes(raw)
        (root/package.SIGNATURE).write_bytes((key or self.key).sign(package.DOMAIN+raw))
        return root

    def initial(self):
        return self.env.select(self.one, self.old, 1)

    def upgrade(self, **kwargs):
        return self.env.select(self.two, self.new, 2, expected_source=self.old, **kwargs)

    def test_selection_and_rollback(self):
        first = self.initial()
        second = self.upgrade()
        third = self.env.rollback(self.old, expected_source=self.new)
        self.assertFalse(first["deployment_authorized"])
        self.assertEqual(second["selected_commit"], self.new)
        self.assertEqual(third["selected_commit"], self.old)
        self.assertEqual([r["action"] for r in self.env.history()], ["select","select","rollback"])
        self.assertEqual(self.env.selected()["commit"], self.old)
        self.assertEqual(len(list(self.env.releases.iterdir())), 2)

    def test_interrupted_upgrade_keeps_pointer_and_receipt_atomic(self):
        self.initial()
        with self.assertRaises(RuntimeError):
            self.upgrade(fail_before_commit=True)
        self.assertEqual(self.env.selected()["commit"], self.old)
        self.assertEqual(len(self.env.history()), 1)
        self.upgrade()
        self.assertEqual(self.env.selected()["commit"], self.new)

    def test_interrupted_rollback_preserves_current(self):
        self.initial()
        self.upgrade()
        with self.assertRaises(RuntimeError):
            self.env.rollback(self.old, expected_source=self.new, fail_before_commit=True)
        self.assertEqual(self.env.selected()["commit"], self.new)
        self.assertEqual(len(self.env.history()), 2)

    def test_wrong_source_does_not_stage(self):
        self.initial()
        with self.assertRaises(PermissionError):
            self.env.select(self.two, self.new, 2, expected_source="c"*40)
        self.assertFalse((self.env.releases/self.new).exists())

    def test_wrong_signature_preserves_source(self):
        self.initial()
        bad = self.bundle(self.new, 2, Ed25519PrivateKey.generate())
        with self.assertRaises(InvalidSignature):
            self.env.select(bad, self.new, 2, expected_source=self.old)
        self.assertEqual(self.env.selected()["commit"], self.old)
        self.assertEqual(len(list(self.env.releases.iterdir())), 1)

    def test_tampered_retained_release_blocks_rollback(self):
        self.initial()
        self.upgrade()
        (self.env.releases/self.old/"connector.pyz").write_bytes(b"tampered")
        with self.assertRaises(ValueError):
            self.env.rollback(self.old, expected_source=self.new)
        self.assertEqual(self.env.selected()["commit"], self.new)

    def test_uncommitted_orphan_is_not_rollback_target(self):
        self.initial()
        with self.assertRaises(RuntimeError):
            self.upgrade(fail_before_commit=True)
        self.env.select(self.bundle("c"*40, 3), "c"*40, 3, expected_source=self.old)
        with self.assertRaises(PermissionError):
            self.env.rollback(self.new, expected_source="c"*40)

    def test_sequence_replay_rejected(self):
        self.initial()
        with self.assertRaises(PermissionError):
            self.env.select(self.bundle(self.new, 1), self.new, 1, expected_source=self.old)

    def test_rollback_does_not_reset_upgrade_sequence_high_water(self):
        self.initial()
        self.upgrade()
        self.env.rollback(self.old, expected_source=self.new)
        for candidate, commit in ((self.two, self.new), (self.bundle("c"*40, 2), "c"*40)):
            with self.assertRaises(PermissionError):
                self.env.select(candidate, commit, 2, expected_source=self.old)
        self.assertEqual(self.env.selected()["commit"], self.old)
        self.assertEqual(len(self.env.history()), 3)
        self.env.select(self.bundle("d"*40, 3), "d"*40, 3, expected_source=self.old)
        self.assertEqual(self.env.selected()["sequence"], 3)

    def test_unsigned_package_rejected(self):
        (self.one/package.SIGNATURE).unlink()
        with self.assertRaises(ValueError):
            self.initial()
        self.assertIsNone(self.env.selected())

    def test_cleanup_is_private(self):
        root = self.env.root
        self.initial()
        self.env.__exit__(None,None,None)
        self.assertFalse(root.exists())
        self.assertTrue(self.one.exists())


if __name__ == "__main__":
    unittest.main()
