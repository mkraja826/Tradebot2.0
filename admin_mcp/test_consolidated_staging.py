"""Signed package materialization tests with disposable directories and keys."""
import tempfile
import unittest
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.exceptions import InvalidSignature
import consolidated_package as package
import consolidated_staging as staging
import test_consolidated_rehearsal as fixture


class StagingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.key = Ed25519PrivateKey.generate()
        self.public = self.key.public_key().public_bytes_raw()
        self.commit = "a"*40
        self.seq = 10
        self.source = fixture.RehearsalTests.bundle(self, self.commit, self.seq)
        self.root = Path(self.tmp.name) / "staging"
        self.root.mkdir(mode=0o700)
        self.digest = package._sha((self.source / package.ENVELOPE).read_bytes())

    def stage(self, digest=None):
        return staging._stage(self.source, self.root, self.commit, self.seq,
                              self.public, self.digest if digest is None else digest)

    def test_materializes_and_checks_every_bootstrap_file(self):
        result = self.stage()
        dest = self.root / self.commit
        expected = package.verified_bootstrap_payload(
            (self.source/"bootstrap.tar.gz").read_bytes(), self.commit, include_inventory=True)
        actual = {p.relative_to(dest/"bootstrap").as_posix():p.read_bytes()
                  for p in (dest/"bootstrap").rglob("*") if p.is_file()}
        self.assertEqual(expected, actual)
        self.assertEqual(result["materialized_files"], len(expected))
        self.assertFalse(result["activation_supported"])
        self.assertFalse(result["deployment_authorized"])
        self.assertEqual(result["status"], "staged_verified")

    def test_signed_inventory_preserved_and_tampering_rejected(self):
        self.stage()
        dest = self.root/self.commit/"bootstrap"
        manifest = dest/"PACKAGE-SHA256.json"
        raw = manifest.read_bytes()
        inventory = package._json(raw)
        self.assertEqual(set(inventory), {p.relative_to(dest).as_posix()
                         for p in dest.rglob("*") if p.is_file()}-{"PACKAGE-SHA256.json"})
        for name,digest in inventory.items():
            self.assertEqual(package._sha((dest/name).read_bytes()),digest)
        manifest.write_bytes(raw+b" ")
        with self.assertRaises(ValueError):
            self.stage()

    def test_missing_staged_inventory_is_not_a_valid_existing_release(self):
        self.stage()
        (self.root/self.commit/"bootstrap"/"PACKAGE-SHA256.json").unlink()
        with self.assertRaises(ValueError):
            self.stage()

    def test_runtime_candidate_readability_and_private_stage_separation(self):
        self.stage()
        private=self.root/self.commit
        self.assertEqual(private.stat().st_mode&0o777,0o700)
        self.assertEqual((private/"bootstrap"/"vm_control.py").stat().st_mode&0o777,0o600)
        runtime=self.root.parent/"runtime"
        runtime.mkdir(mode=0o755)
        result=staging._stage(private/"bundle",runtime,self.commit,self.seq,
                              self.public,self.digest,runtime_readable=True)
        self.assertTrue(result["runtime_readable"])
        self.assertFalse(result["activation_supported"])
        self.assertFalse(result["deployment_authorized"])
        target=runtime/self.commit
        for p in [target,*target.rglob("*")]:
            self.assertEqual(p.stat().st_mode&0o777,0o755 if p.is_dir() else 0o644)
        self.assertEqual(private.stat().st_mode&0o777,0o700)
        repeat=staging._stage(private/"bundle",runtime,self.commit,self.seq,
                              self.public,self.digest,runtime_readable=True)
        self.assertEqual(repeat["status"],"already_staged_verified")

    def test_runtime_candidate_rejects_permission_drift(self):
        runtime=self.root.parent/"runtime"
        runtime.mkdir(mode=0o755)
        staging._stage(self.source,runtime,self.commit,self.seq,
                       self.public,self.digest,runtime_readable=True)
        (runtime/self.commit/"bootstrap"/"vm_control.py").chmod(0o666)
        with self.assertRaises(PermissionError):
            staging._stage(self.source,runtime,self.commit,self.seq,
                           self.public,self.digest,runtime_readable=True)

    def test_repeat_is_idempotent(self):
        self.stage()
        self.assertEqual(self.stage()["status"], "already_staged_verified")
        self.assertEqual({p.name for p in self.root.iterdir()}, {".stage.lock", self.commit})

    def test_wrong_review_digest_cannot_publish(self):
        with self.assertRaises(PermissionError):
            self.stage("b"*64)
        self.assertFalse((self.root/self.commit).exists())
        self.assertEqual({p.name for p in self.root.iterdir()}, {".stage.lock"})

    def test_invalid_signature_cannot_publish(self):
        (self.source/package.SIGNATURE).write_bytes(b"x"*64)
        with self.assertRaises(InvalidSignature):
            self.stage()
        self.assertFalse((self.root/self.commit).exists())

    def test_tampered_staged_file_rejected_without_overwrite(self):
        self.stage()
        target = self.root/self.commit/"bootstrap"/"vm_control.py"
        target.write_bytes(b"tampered")
        with self.assertRaises(ValueError):
            self.stage()
        self.assertEqual(target.read_bytes(), b"tampered")

    def test_extra_staged_file_rejected(self):
        self.stage()
        (self.root/self.commit/"bootstrap"/"extra.py").touch()
        with self.assertRaises(ValueError):
            self.stage()

    def test_symlink_source_member_rejected(self):
        path = self.source/"manifest.json"
        original = self.source.parent/"external.json"
        path.rename(original)
        path.symlink_to(original)
        with self.assertRaises(OSError):
            self.stage()
        self.assertFalse((self.root/self.commit).exists())


if __name__ == "__main__":
    unittest.main()
