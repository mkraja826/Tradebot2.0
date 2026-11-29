import tempfile
import unittest
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from approval_audit_chain import append
from approval_checkpoint_signer import advance

class SignerTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"archive"
        self.key=b"k"*32
        self.private=Ed25519PrivateKey.generate().private_bytes_raw()
        append(self.path,self.key,{"event":"claimed"})
    def sign(self,previous=None):
        with self.path.open("rb") as stream:
            return advance(stream,self.key,"isolated",self.private,previous)
    def test_advance(self):
        first=self.sign()
        append(self.path,self.key,{"event":"completed"})
        self.assertEqual(self.sign(first)[0]["count"],2)
    def test_reject_rollback(self):
        first=self.sign()
        self.path.write_bytes(b"")
        with self.assertRaises(ValueError): self.sign(first)
    def test_reject_fork(self):
        first=self.sign()
        self.path.unlink()
        append(self.path,self.key,{"event":"different"})
        with self.assertRaises(ValueError): self.sign(first)
