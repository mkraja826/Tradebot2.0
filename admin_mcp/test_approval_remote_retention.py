import sqlite3
import tempfile
from pathlib import Path
from approval_audit_chain import append
from approval_checkpoint_extension import attest
import unittest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.exceptions import InvalidSignature
from approval_remote_retention import retain,verify_receipt,DOMAIN
from approval_audit_chain import canonical

class RemoteTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.signer=Ed25519PrivateKey.generate()
        self.remote=Ed25519PrivateKey.generate()
        self.nonce="a"*64
    def put(self,count,head="b"*64,signature=None,extension_signature=None):
        cp={"archive_id":"isolated","count":count,"head":head}
        sig=self.signer.sign(DOMAIN+canonical(cp)) if signature is None else signature
        receipt,rsig=retain(self.db,"isolated",cp,sig,self.signer.public_key().public_bytes_raw(),self.remote.private_bytes_raw(),self.nonce,extension_signature=extension_signature)
        return cp,receipt,rsig
    def test_advance(self):
        self.put(1)
        cp2={"archive_id":"isolated","count":2,"head":"b"*64}
        statement={"archive_id":"isolated","previous_count":1,"previous_head":"b"*64,"checkpoint":cp2}
        cp,r,s=self.put(2,extension_signature=self.signer.sign(b"recover-extension-v1\x00"+canonical(statement)))
        verify_receipt(r,s,cp,self.nonce,self.remote.public_key().public_bytes_raw())
    def test_rollback(self):
        self.put(2)
        with self.assertRaises(ValueError): self.put(1)
    def test_fork(self):
        self.put(2)
        with self.assertRaises(ValueError): self.put(2,"c"*64)
    def test_bad_signature(self):
        with self.assertRaises(InvalidSignature): self.put(1,signature=b"x"*64)
    def test_replayed_receipt(self):
        cp,r,s=self.put(1)
        with self.assertRaises(ValueError): verify_receipt(r,s,cp,"d"*64,self.remote.public_key().public_bytes_raw())

    def test_higher_count_without_extension(self):
        self.put(1)
        with self.assertRaises(InvalidSignature): self.put(2)
    def test_real_archive_extension(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"archive"
            key=b"k"*32
            count,head=append(path,key,{})
            cp={"archive_id":"isolated","count":count,"head":head}
            sig=self.signer.sign(DOMAIN+canonical(cp))
            args=(self.signer.public_key().public_bytes_raw(),self.remote.private_bytes_raw(),self.nonce)
            retain(self.db,"isolated",cp,sig,*args)
            append(path,key,{"next":1})
            with path.open("rb") as stream:
                new,ns,ext=attest(stream,key,"isolated",cp,sig,self.signer.private_bytes_raw())
            retain(self.db,"isolated",new,ns,*args,extension_signature=ext)
            self.assertEqual(new["count"],2)
            path.write_bytes(b"")
            append(path,key,{"fork":1})
            append(path,key,{"fork":2})
            with path.open("rb") as stream:
                with self.assertRaises(ValueError): attest(stream,key,"isolated",cp,sig,self.signer.private_bytes_raw())
