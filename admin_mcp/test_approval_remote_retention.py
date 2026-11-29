import sqlite3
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
    def put(self,count,head="b"*64,signature=None):
        cp={"archive_id":"isolated","count":count,"head":head}
        sig=self.signer.sign(DOMAIN+canonical(cp)) if signature is None else signature
        receipt,rsig=retain(self.db,"isolated",cp,sig,self.signer.public_key().public_bytes_raw(),self.remote.private_bytes_raw(),self.nonce)
        return cp,receipt,rsig
    def test_advance(self):
        self.put(1)
        cp,r,s=self.put(2)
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
