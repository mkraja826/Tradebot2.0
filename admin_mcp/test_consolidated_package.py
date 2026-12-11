"""Synthetic bundle integrity tests; no installer, live key or service calls."""
import hashlib
import io
import json
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.exceptions import InvalidSignature
import consolidated_package as package


class ConsolidatedPackageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.rev = "a" * 40
        self.seq = 7
        self.files = {name: b"fixture\n" for name in package.REQUIRED_BOOTSTRAP}
        for name in package.CONNECTOR_MEMBERS:
            self.files.setdefault("vm_connector.py" if name == "__main__.py" else name, b"fixture\n")
        self.files["BUILD-REVISION.json"] = json.dumps(
            {"commit": self.rev, "source": "committed_git_objects"}).encode()
        with zipfile.ZipFile(self.root / "connector.pyz", "w") as archive:
            for name in sorted(package.CONNECTOR_MEMBERS):
                archive.writestr(name, self.files["vm_connector.py" if name == "__main__.py" else name])
        (self.root / "manifest.json").write_bytes(package._canonical({
            "commit": self.rev, "sequence": self.seq,
            "sha256": package._sha((self.root / "connector.pyz").read_bytes())}))
        self.bootstrap()
        self.envelope()

    def bootstrap(self, extra=None):
        files = dict(self.files)
        files["PACKAGE-SHA256.json"] = package._canonical(
            {name: package._sha(data) for name, data in files.items()})
        with tarfile.open(self.root / "bootstrap.tar.gz", "w:gz") as archive:
            for name, data in files.items():
                info = tarfile.TarInfo("recover-release-admin/" + name)
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
            if extra is not None:
                info = tarfile.TarInfo(extra)
                info.type = tarfile.SYMTYPE
                info.linkname = "/etc/passwd"
                archive.addfile(info)

    def envelope(self):
        artifacts = {}
        for name in package.ARTIFACTS:
            raw = (self.root / name).read_bytes()
            artifacts[name] = {"bytes": len(raw), "sha256": package._sha(raw)}
        (self.root / package.ENVELOPE).write_bytes(package._canonical({
            "version": 3, "commit": self.rev, "sequence": self.seq,
            "scope": "offline_admin_candidate", "artifacts": artifacts}))

    def check(self):
        return package.verify_contents(self.root, self.rev, self.seq)

    def test_unsigned_integrity_does_not_authorize(self):
        result = self.check()
        self.assertTrue(result["integrity_verified"])
        self.assertFalse(result["signature_verified"])
        self.assertFalse(result["deployment_authorized"])

    def test_tampered_artifact_rejected(self):
        with (self.root / "bootstrap.tar.gz").open("ab") as stream:
            stream.write(b"modified")
        with self.assertRaises(ValueError):
            self.check()

    def test_revision_and_sequence_binding(self):
        for rev, seq in (("b"*40, self.seq), (self.rev, 8)):
            with self.assertRaises(ValueError):
                package.verify_contents(self.root, rev, seq)

    def test_missing_backend_file(self):
        del self.files["admin_operation_worker.py"]
        self.bootstrap()
        self.envelope()
        with self.assertRaisesRegex(ValueError, "required bootstrap"):
            self.check()

    def test_connector_bootstrap_mismatch(self):
        self.files["tb2_admin.py"] = b"changed"
        self.bootstrap()
        self.envelope()
        with self.assertRaisesRegex(ValueError, "source differ"):
            self.check()

    def test_symlink_member_rejected(self):
        self.bootstrap("recover-release-admin/bad.py")
        self.envelope()
        with self.assertRaises(ValueError):
            self.check()

    def test_systemd_template_unit_is_valid(self):
        self.files["systemd/recover-admin-host@.service"] = b"[Service]\n"
        self.bootstrap()
        self.envelope()
        self.assertTrue(self.check()["integrity_verified"])

    def test_unexpected_artifact_rejected(self):
        (self.root / "unexpected").touch()
        with self.assertRaises(ValueError):
            self.check()

    def test_signature_and_wrong_key(self):
        key = Ed25519PrivateKey.generate()
        raw = (self.root / package.ENVELOPE).read_bytes()
        (self.root / package.SIGNATURE).write_bytes(key.sign(package.DOMAIN + raw))
        result = package.verify_signature(self.root, self.rev, self.seq, key.public_key().public_bytes_raw())
        self.assertTrue(result["signature_verified"])
        self.assertFalse(result["deployment_authorized"])
        with self.assertRaises(InvalidSignature):
            package.verify_signature(self.root, self.rev, self.seq,
                Ed25519PrivateKey.generate().public_key().public_bytes_raw())

    def test_v2_domain_signature_not_accepted(self):
        key = Ed25519PrivateKey.generate()
        raw = (self.root / package.ENVELOPE).read_bytes()
        (self.root / package.SIGNATURE).write_bytes(key.sign(b"recover-admin-vm-connector-v1\0" + raw))
        with self.assertRaises(InvalidSignature):
            package.verify_signature(self.root, self.rev, self.seq, key.public_key().public_bytes_raw())

    def test_installed_pr153_contract_preserves_signature_and_exact_commit_scope(self):
        self.rev=package.PRIOR_GOLD_ADMIN_COMMIT
        for name in package.REQUIRED_BOOTSTRAP-package.PRIOR_GOLD_ADMIN_REQUIRED:self.files.pop(name,None)
        self.files['BUILD-REVISION.json']=package._canonical(dict(commit=self.rev,source='committed_git_objects'))
        (self.root/'manifest.json').write_bytes(package._canonical(dict(commit=self.rev,sequence=self.seq,
            sha256=package._sha((self.root/'connector.pyz').read_bytes()))))
        self.bootstrap();self.envelope()
        self.assertTrue(self.check()['integrity_verified'])
        key=Ed25519PrivateKey.generate()
        with self.assertRaises(FileNotFoundError):
            package.verify_signature(self.root,self.rev,self.seq,key.public_key().public_bytes_raw())
        (self.root/package.SIGNATURE).write_bytes(key.sign(package.DOMAIN+(self.root/package.ENVELOPE).read_bytes()))
        self.assertTrue(package.verify_signature(self.root,self.rev,self.seq,key.public_key().public_bytes_raw())['signature_verified'])
        # Identical old field inventory cannot impersonate any new revision,
        # even when its unsigned revision marker is changed to match.
        self.files['BUILD-REVISION.json']=package._canonical(dict(commit='c'*40,source='committed_git_objects'))
        self.bootstrap()
        with self.assertRaisesRegex(ValueError,'required bootstrap artifact missing'):
            package.verified_bootstrap_payload((self.root/'bootstrap.tar.gz').read_bytes(),'c'*40)


if __name__ == "__main__":
    unittest.main()
