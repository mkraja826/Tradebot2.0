"""Ephemeral test signatures only; no production keys or approvals."""
import json
import unittest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.exceptions import InvalidSignature
from gold_release_registry import operational_review,OPERATIONAL_REVIEW_DOMAIN,COMPOSITE_DOMAIN

class OperationalReviewTests(unittest.TestCase):
    def setUp(self):
        self.key=Ed25519PrivateKey.generate()
        self.args=dict(commit='a'*40,manifest='b'*64,admin_commit='c'*40,
                       admin_manifest='d'*64,base_manifest='e'*64,now=200)
        self.doc=dict(version=1,symbol='XAUTUSD',environment='demo',gold_commit='a'*40,
            gold_manifest_sha256='b'*64,admin_commit='c'*40,admin_manifest_sha256='d'*64,
            base_manifest_sha256='e'*64,review_reference='https://github.com/mkraja826/Tradebot2.0/pull/155#pullrequestreview-1',
            reviewed_at=100,expires_at=300,scope='gold_demo_operational_review',deployment_authorized=False)
    def check(self,doc=None,*,domain=OPERATIONAL_REVIEW_DOMAIN,key=None):
        raw=json.dumps(self.doc if doc is None else doc,sort_keys=True,separators=(',',':')).encode()
        signature=(self.key if key is None else key).sign(domain+raw)
        return operational_review(raw,signature,self.key.public_key().public_bytes_raw(),**self.args)
    def test_explicit_bound_review_never_authorizes_deployment(self):
        result=self.check()
        self.assertTrue(result['independent_review_verified'])
        self.assertFalse(result['deployment_authorized']);self.assertEqual(result['execution_effect'],'none')
    def test_release_signature_is_not_operational_review(self):
        with self.assertRaises(InvalidSignature):self.check(domain=COMPOSITE_DOMAIN)
    def test_untrusted_key_is_rejected(self):
        with self.assertRaises(InvalidSignature):self.check(key=Ed25519PrivateKey.generate())
    def test_exact_gold_admin_and_rollback_bindings(self):
        for field in ('gold_commit','gold_manifest_sha256','admin_commit','admin_manifest_sha256','base_manifest_sha256'):
            with self.subTest(field=field):
                with self.assertRaises(PermissionError):self.check(dict(self.doc,**{field:'f'*len(self.doc[field])}))
    def test_no_production_or_execution_authority(self):
        for patch in ({'environment':'live'},{'symbol':'BTCUSD'},{'deployment_authorized':True},{'version':True}):
            with self.subTest(patch=patch):
                with self.assertRaises(PermissionError):self.check(dict(self.doc,**patch))
    def test_review_clock_bounds(self):
        for patch in ({'reviewed_at':201},{'expires_at':200},{'expires_at':100+31*86400},{'reviewed_at':True}):
            with self.subTest(patch=patch):
                with self.assertRaises(PermissionError):self.check(dict(self.doc,**patch))
    def test_precise_review_reference_required(self):
        with self.assertRaises(ValueError):self.check(dict(self.doc,review_reference='approved'))
    def test_unknown_proof_flags_are_rejected(self):
        with self.assertRaises(PermissionError):self.check(dict(self.doc,reviewer_approved=True))

if __name__=='__main__':unittest.main()
