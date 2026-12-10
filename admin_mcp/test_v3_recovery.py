"""V3 recovery proof tests; no live installer or service changes."""
import json,tempfile,unittest
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import consolidated_package as package
import consolidated_recovery as recovery
from test_consolidated_package import ConsolidatedPackageTests

class V3RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.f=ConsolidatedPackageTests("test_unsigned_integrity_does_not_authorize")
        self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.key=Ed25519PrivateKey.generate()
        self.f.rev=package.PRIOR_V3_COMMIT
        self.f.files["BUILD-REVISION.json"]=json.dumps(dict(commit=self.f.rev,source="committed_git_objects")).encode()
        # Simulate the actual earlier V3 format, without any new Gold modules.
        for n in package.REQUIRED_BOOTSTRAP-package.PRIOR_V3_REQUIRED:self.f.files.pop(n,None)
        (self.f.root/"manifest.json").write_bytes(package._canonical(dict(commit=self.f.rev,sequence=self.f.seq,sha256=package._sha((self.f.root/"connector.pyz").read_bytes()))))
        self.f.bootstrap();self.f.envelope()
        (self.f.root/package.SIGNATURE).write_bytes(self.key.sign(package.DOMAIN+(self.f.root/package.ENVELOPE).read_bytes()))
        (self.root/"connector").mkdir()
        for p in self.f.root.iterdir():(self.root/"connector"/p.name).write_bytes(p.read_bytes())
        payload=package.verified_bootstrap_payload((self.f.root/"bootstrap.tar.gz").read_bytes(),self.f.rev,include_inventory=True)
        for n,b in payload.items():
            p=self.root/"bootstrap"/n;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b)
        self.save()
    def save(self,drift=None):
        files={p.relative_to(self.root).as_posix():package._sha(p.read_bytes()) for p in self.root.rglob("*") if p.is_file() and p.name!="RECOVERY-INVENTORY.json"}
        doc=dict(active_commit=self.f.rev,active_sequence=self.f.seq,files=files,bootstrap_drift=drift or [],scope="installed_code_only_no_policies_or_ledgers")
        raw=package._canonical(doc);(self.root/"RECOVERY-INVENTORY.json").write_bytes(raw);self.md=package._sha(raw)
    def verify(self):return recovery.verify_snapshot(self.root,self.f.rev,self.md,self.key.public_key().public_bytes_raw())
    def test_signed_v3_recovery(self):
        r=self.verify();self.assertTrue(r["bootstrap_signature_verified"]);self.assertFalse(r["deployment_authorized"])
    def test_drift_even_if_rehashed_rejected(self):
        (self.root/"bootstrap"/"host_operations.py").write_bytes(b"tampered")
        self.save(["host_operations.py"])
        with self.assertRaises(PermissionError):self.verify()
    def test_missing_envelope_signature_rejected(self):
        (self.root/"connector"/package.SIGNATURE).unlink();self.save()
        with self.assertRaises(ValueError):self.verify()
    def test_old_requirements_only_exact_prior_revision(self):
        with self.assertRaises(ValueError):
            package.verified_bootstrap_payload((self.f.root/"bootstrap.tar.gz").read_bytes(),"c"*40)
