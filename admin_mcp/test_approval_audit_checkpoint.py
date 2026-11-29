import tempfile
import unittest
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.exceptions import InvalidSignature
from approval_audit_chain import append,canonical
from approval_audit_checkpoint import verify_checkpoint

class CheckpointTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"archive"
        self.key=b"k"*32
        self.signer=Ed25519PrivateKey.generate()
        count,head=append(self.path,self.key,{"event":"claimed"})
        self.checkpoint={"archive_id":"isolated","count":count,"head":head}
        self.signature=self.signer.sign(b"recover-audit-checkpoint-v1\x00"+canonical(self.checkpoint))
    def check(self,archive_id="isolated"):
        with self.path.open("rb") as stream:
            return verify_checkpoint(stream,self.key,archive_id,self.checkpoint,self.signature,self.signer.public_key().public_bytes_raw())
    def test_valid(self):
        self.assertEqual(self.check()[0],1)
    def test_append(self):
        append(self.path,self.key,{"event":"completed"})
        self.assertEqual(self.check()[0],2)
    def test_truncate(self):
        self.path.write_bytes(b"")
        with self.assertRaises(ValueError): self.check()
    def test_fork(self):
        self.path.unlink()
        append(self.path,self.key,{"event":"different"})
        with self.assertRaises(ValueError): self.check()
    def test_wrong_archive(self):
        with self.assertRaises(ValueError): self.check("other")
    def test_modified_checkpoint(self):
        self.checkpoint["count"]=0
        with self.assertRaises(InvalidSignature): self.check()
