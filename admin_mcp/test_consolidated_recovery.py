import json
from pathlib import Path
import tempfile
import unittest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.exceptions import InvalidSignature
import consolidated_recovery as recovery
from consolidated_package import _sha


class RecoverySnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.key=Ed25519PrivateKey.generate()
        self.commit="a"*40
        code=b"fixture"
        connector=json.dumps({"commit":self.commit,"sequence":1,"sha256":_sha(code)}).encode()
        files={"connector/connector.pyz":code,"connector/manifest.json":connector,
               "connector/manifest.sig":self.key.sign(recovery.V2_DOMAIN+connector),
               "bootstrap/host_operations.py":b"installed drift",
               "bootstrap/PACKAGE-SHA256.json":json.dumps({"host_operations.py":_sha(b"original")}).encode()}
        for name,data in files.items():
            p=self.root/name;p.parent.mkdir(exist_ok=True,parents=True);p.write_bytes(data)
        self.doc={"active_commit":self.commit,"active_sequence":1,
                  "files":{n:_sha(b) for n,b in files.items()},"bootstrap_drift":["host_operations.py"],
                  "scope":"installed_code_only_no_policies_or_ledgers"}
        self.save()

    def save(self):
        raw=json.dumps(self.doc,sort_keys=True).encode()
        (self.root/"RECOVERY-INVENTORY.json").write_bytes(raw)
        self.digest=_sha(raw)

    def verify(self,key=None):
        return recovery.verify_snapshot(self.root,self.commit,self.digest,key or self.key.public_key().public_bytes_raw())

    def test_verified_drift_preserves_limitations(self):
        r=self.verify()
        self.assertTrue(r["signed_connector_verified"])
        self.assertFalse(r["bootstrap_signature_verified"])
        self.assertFalse(r["rollback_commissioned"])
        self.assertFalse(r["deployment_authorized"])
        self.assertEqual(r["bootstrap_drift"],["host_operations.py"])

    def test_modified_backup_rejected(self):
        (self.root/"bootstrap/host_operations.py").write_bytes(b"modified")
        with self.assertRaises(ValueError): self.verify()

    def test_inventory_binding_rejected(self):
        self.digest="b"*64
        with self.assertRaises(PermissionError): self.verify()

    def test_wrong_signer_rejected(self):
        with self.assertRaises(InvalidSignature):
            self.verify(Ed25519PrivateKey.generate().public_key().public_bytes_raw())

    def test_undeclared_file_rejected(self):
        (self.root/"bootstrap/extra.py").write_bytes(b"fixture")
        with self.assertRaises(ValueError): self.verify()

    def test_missing_drift_record_rejected(self):
        self.doc["bootstrap_drift"]=[]
        self.save()
        with self.assertRaises(ValueError): self.verify()

    def test_symlink_rejected(self):
        target=self.root/"bootstrap/host_operations.py"
        target.unlink()
        target.symlink_to(self.root/"connector/connector.pyz")
        with self.assertRaises(PermissionError): self.verify()

if __name__=="__main__":
    unittest.main()
