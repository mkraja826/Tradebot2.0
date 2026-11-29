import tempfile
import unittest
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from approval_audit_chain import append
from approval_checkpoint_retention import retain,load

class RetentionTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.archive=self.root/"archive"
        self.key=b"k"*32
        self.private=Ed25519PrivateKey.generate().private_bytes_raw()
        append(self.archive,self.key,{})
    def retain(self,**kw):
        return retain(self.root,self.archive,self.key,"isolated",self.private,**kw)
    def test_missing(self):
        with self.assertRaises(FileNotFoundError): self.retain()
    def test_advance(self):
        self.retain(bootstrap=True)
        append(self.archive,self.key,{})
        self.assertEqual(self.retain()["count"],2)
        self.assertEqual(load(self.root/"latest.json")[0]["count"],2)
    def test_no_rebootstrap(self):
        self.retain(bootstrap=True)
        with self.assertRaises(ValueError): self.retain(bootstrap=True)
    def test_rollback_preserves_checkpoint(self):
        self.retain(bootstrap=True)
        before=(self.root/"latest.json").read_bytes()
        self.archive.write_bytes(b"")
        with self.assertRaises(ValueError): self.retain()
        self.assertEqual((self.root/"latest.json").read_bytes(),before)
