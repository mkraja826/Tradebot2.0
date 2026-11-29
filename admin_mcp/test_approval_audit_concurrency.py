import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from approval_audit_chain import append
from approval_checkpoint_retention import retain,load
from approval_audit_checkpoint import verify_checkpoint

class ConcurrencyTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.archive=self.root/"archive"
        self.key=b"k"*32
        signer=Ed25519PrivateKey.generate()
        self.private=signer.private_bytes_raw()
        self.public=signer.public_key().public_bytes_raw()
        append(self.archive,self.key,{})
        self.sign(bootstrap=True)
    def sign(self,**kw):
        return retain(self.root,self.archive,self.key,"isolated",self.private,**kw)
    def loader(self):
        checkpoint,signature=load(self.root/"latest.json")
        return "isolated",checkpoint,signature,self.public
    def collect(self):
        return append(self.archive,self.key,{},checkpoint_loader=self.loader)
    def test_concurrent_sign_and_collect(self):
        barrier=Barrier(6,timeout=10)
        def run(i):
            barrier.wait()
            return self.collect() if i%2 else self.sign()
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(run,range(6)))
        self.assertEqual(self.sign()["count"],4)
        with self.archive.open("rb") as stream:
            self.assertEqual(verify_checkpoint(stream,self.key,*self.loader())[0],4)
    def test_truncated_archive_not_appended(self):
        self.archive.write_bytes(b"")
        with self.assertRaises(ValueError): self.collect()
        self.assertEqual(self.archive.read_bytes(),b"")
    def test_missing_archive_not_recreated(self):
        self.archive.unlink()
        with self.assertRaises(FileNotFoundError): self.collect()
        self.assertFalse(self.archive.exists())
