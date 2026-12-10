"""Single-envelope review binding tests, using ephemeral keys only."""
from test_consolidated_package import ConsolidatedPackageTests
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.exceptions import InvalidSignature
import consolidated_package as package
from gold_package_binding import bound_policy,NAME
from pathlib import Path
import unittest,json

class BindingTests(unittest.TestCase):
    def setUp(self):
        self.fixture=ConsolidatedPackageTests("test_unsigned_integrity_does_not_authorize")
        self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.doc=json.loads((Path(__file__).parent/NAME).read_bytes())
        self.key=Ed25519PrivateKey.generate()
    def build(self):
        self.fixture.files[NAME]=package._canonical(self.doc)
        self.fixture.bootstrap();self.fixture.envelope()
    def check(self,key=None):
        f=self.fixture
        return bound_policy(f.root,f.rev,f.seq,public_key=key)
    def test_missing_binding(self):
        with self.assertRaises(ValueError):self.check()
    def test_unsigned_binding(self):
        self.build();r,p=self.check()
        self.assertFalse(r["signature_verified"]);self.assertIsNone(p["public_key_sha256"])
        self.assertFalse(r["deployment_authorized"])
    def test_one_signature_binds_gold_policy(self):
        self.build();f=self.fixture
        (f.root/package.SIGNATURE).write_bytes(self.key.sign(package.DOMAIN+(f.root/package.ENVELOPE).read_bytes()))
        r,p=self.check(self.key.public_key().public_bytes_raw())
        self.assertTrue(r["signature_verified"])
        self.assertEqual(p["manifest_sha256"],self.doc["gold_policy"]["manifest_sha256"])
        self.doc["gold_policy"]["manifest_sha256"]="0"*64;self.build()
        with self.assertRaises(InvalidSignature):self.check(self.key.public_key().public_bytes_raw())
    def test_second_key_policy_rejected(self):
        self.doc["gold_policy"]["public_key_sha256"]="1"*64;self.build()
        with self.assertRaises(ValueError):self.check()
    def test_non_demo_scope_rejected(self):
        self.doc["gold_policy"]["environment"]="live";self.build()
        with self.assertRaises(ValueError):self.check()
