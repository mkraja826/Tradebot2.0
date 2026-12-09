"""Disposable cryptographic fixtures; no live signer or approval ledger."""
import unittest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from cryptography.exceptions import InvalidSignature
from rollback_migration_binding import verify_response,request_parameters,ROOT
from approval_rollback_authorization import DOMAIN
from approval_audit_chain import canonical

class MigrationBindingTests(unittest.TestCase):
    def setUp(self):
        self.signer=Ed25519PrivateKey.generate()
        self.key=self.signer.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
        self.release=Ed25519PrivateKey.generate().public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
        self.review={"target":"a"*40,"source":"b"*40}
        self.rid="c"*64
        self.now=1000000
        self.auth={"root":ROOT,"from":self.review["target"],"to":self.review["source"],"nonce":self.rid,"expires":self.now+180}
    def response(self,**changes):
        auth=dict(self.auth,**changes)
        return {"authorization":auth,"signature":self.signer.sign(DOMAIN+canonical(auth)).hex()}
    def verify(self,value,**kwargs):
        return verify_response(value,self.review,self.rid,self.key,self.release,now=self.now,**kwargs)
    def test_exact_handoff(self):
        self.assertEqual(self.verify(self.response(),minimum_seconds=120)[0],self.auth)
        self.assertEqual(request_parameters(self.review),{"root":ROOT,"source":"a"*40,"target":"b"*40})
    def test_wrong_scope_and_request_denied_even_if_signed(self):
        for change in ({"root":"/tmp/other"},{"from":"d"*40},{"to":"d"*40},{"nonce":"e"*64}):
            with self.assertRaises(PermissionError):self.verify(self.response(**change))
    def test_expired_or_short_lifetime_denied(self):
        for expiry in (self.now-1,self.now+301,self.now+119):
            with self.assertRaises(PermissionError):self.verify(self.response(expires=expiry),minimum_seconds=120)
    def test_tampered_signature_denied(self):
        value=self.response();value["signature"]="00"*64
        with self.assertRaises(InvalidSignature):self.verify(value)
    def test_shared_key_denied(self):
        with self.assertRaises(PermissionError):
            verify_response(self.response(),self.review,self.rid,self.key,self.key,now=self.now)
