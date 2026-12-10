"""Registry integration with a signed Admin envelope; ephemeral fixture keys only."""
import json
from unittest import TestCase
from unittest.mock import patch
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.exceptions import InvalidSignature
import consolidated_package as package
import vm_release
from gold_release_registry import Registry
from gold_package_binding import NAME
from test_gold_composite_registry import CompositeRegistryTests
from test_consolidated_package import ConsolidatedPackageTests

class AdminEnvelopeRegistryTests(TestCase):
    def setUp(self):
        self.gold=CompositeRegistryTests("test_register_composite")
        self.gold.setUp();self.addCleanup(self.gold.tearDown)
        self.admin=ConsolidatedPackageTests("test_unsigned_integrity_does_not_authorize")
        self.admin.setUp();self.addCleanup(self.admin.doCleanups)
        self.key=Ed25519PrivateKey.generate()
        self.keyroot=self.gold.root/"keys";self.keyroot.mkdir()
        (self.keyroot/"release.pub").write_bytes(self.key.public_key().public_bytes_raw())
        self.adminroot=self.gold.root/"admin";self.adminroot.mkdir()
        self.bundle=self.adminroot/self.admin.rev
        self.admin.root.rename(self.bundle);self.admin.root=self.bundle
        self.binding=self.gold.root/"admin-binding.json"
        self.registry=Registry(self.gold.root,self.gold.policy,self.gold.base.parent,self.gold.stage.parent,
            trust=lambda p:p,directory=lambda p:p,admin_binding_policy=self.binding)
        for key,value in (("KEYS",self.keyroot),("CONSOLIDATED_CANDIDATES",self.adminroot)):
            p=patch.object(vm_release,key,value);p.start();self.addCleanup(p.stop)
    def sign(self,policy=None):
        a=self.admin
        a.files[NAME]=package._canonical(dict(version=1,scope="gold_demo_review_binding",
                                            gold_policy=self.gold.p if policy is None else policy))
        a.bootstrap();a.envelope()
        raw=(a.root/package.ENVELOPE).read_bytes()
        (a.root/package.SIGNATURE).write_bytes(self.key.sign(package.DOMAIN+raw))
        self.binding.write_text(json.dumps(dict(version=1,admin_commit=a.rev,sequence=a.seq,
                                                admin_manifest_sha256=package._sha(raw))))
    def inspect(self):
        return self.registry.inspect(self.gold.p["commit"],self.gold.p["manifest_sha256"])
    def test_no_provisioning_unsigned(self):
        self.assertFalse(self.inspect()["signature_verified"])
    def test_signed_admin_binding(self):
        self.sign()
        r=self.registry.register(self.gold.p["commit"],self.gold.p["manifest_sha256"])
        self.assertTrue(r["signature_verified"]);self.assertTrue(r["registered"])
        self.assertFalse(r["deployment_authorized"]);self.assertFalse(r["independent_review_verified"])
    def test_wrong_gold_manifest(self):
        self.sign(dict(self.gold.p,manifest_sha256="f"*64))
        with self.assertRaises(PermissionError):self.inspect()
    def test_wrong_admin_manifest(self):
        self.sign()
        q=json.loads(self.binding.read_text());q["admin_manifest_sha256"]="f"*64
        self.binding.write_text(json.dumps(q))
        with self.assertRaises(PermissionError):self.inspect()
    def test_wrong_admin_signature(self):
        self.sign()
        (self.bundle/package.SIGNATURE).write_bytes(b"0"*64)
        with self.assertRaises(InvalidSignature):self.inspect()
    def test_gold_tampered(self):
        self.sign()
        (self.gold.c/"recover_trading/other.py").write_bytes(b"bad")
        with self.assertRaises(ValueError):self.inspect()
    def test_no_caller_chosen_paths(self):
        self.sign()
        q=json.loads(self.binding.read_text());q["path"]="/tmp"
        self.binding.write_text(json.dumps(q))
        with self.assertRaises(ValueError):self.inspect()
