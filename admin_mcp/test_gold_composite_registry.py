"""Composite registry tests; all signatures use ephemeral test-only keys."""
import json,pathlib,tempfile,unittest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from gold_release_registry import Registry,DOMAIN,COMPOSITE_DOMAIN,blob,sha,PATCH_PATHS,OVERLAY_PATHS

class CompositeRegistryTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.root=pathlib.Path(self.t.name)
        self.base=self.root/"releases"/"gold-v21-old";self.stage=self.root/"review"/("b"*40)
        self.c=self.stage/"package";self.policy=self.root/"policy.json"
        for d in (self.base,self.c,self.root/"gold-release-registry"):d.mkdir(parents=True)
        before={};intermediate={};after={}
        for name in sorted(PATCH_PATHS|OVERLAY_PATHS|{"recover_trading/other.py"}):
            if name not in {"tests/test_gold_precision_recovery.py","tests/test_gold_runtime_gate_integration.py","recover_trading/gold_runtime_gate.py"}:
                f=self.base/name;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(b"old")
                before[name]=sha(b"old")
            if name in before or name in PATCH_PATHS:
                intermediate[name]=sha(b"recovery" if name in PATCH_PATHS else b"old")
            raw=b"runtime" if name in OVERLAY_PATHS else b"recovery" if name in PATCH_PATHS else b"old"
            f=self.c/name;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(raw);after[name]=sha(raw)
        old=self.base/"management-window-manifest.json";old.write_text(json.dumps({"sha256":before}))
        self.p={"version":2,"symbol":"XAUTUSD","environment":"demo","commit":"b"*40,
                "manifest_sha256":"","base_release":self.base.name,"base_manifest_sha256":sha(old.read_bytes()),
                "patch_blobs":{p:blob((self.c/p).read_bytes()) for p in PATCH_PATHS},"public_key_sha256":None,
                "recovery_commit":"a"*40,"recovery_review_manifest_sha256":"",
                "runtime_overlay_blobs":{p:blob((self.c/p).read_bytes()) for p in OVERLAY_PATHS}}
        self.common={"symbol":"XAUTUSD","scope":"demo_only","base_release":self.p["base_release"],
                     "base_manifest_sha256":self.p["base_manifest_sha256"],"signature_verified":False,"deployment_authorized":False}
        self.recovery=dict(self.common,state="unsigned_review_only",patch_commit=self.p["recovery_commit"],
                           patch_blobs=self.p["patch_blobs"],sha256=intermediate)
        self.recovery_file=self.stage/"recovery-review-manifest.json"
        self.m=self.c/"composite-review-manifest.json"
        self.data=dict(self.common,schema_version=1,state="unsigned_composite_review_only",
                       recovery_review_manifest_sha256="",recovery_commit=self.p["recovery_commit"],
                       runtime_overlay_commit=self.p["commit"],recovery_patch_blobs=self.p["patch_blobs"],
                       runtime_overlay_blobs=self.p["runtime_overlay_blobs"],sha256=after,
                       independent_review_verified=False,execution_effect="none")
        self.write()
        self.r=Registry(self.root,self.policy,self.base.parent,self.stage.parent,trust=lambda p:p,directory=lambda p:p)
    def tearDown(self):self.t.cleanup()
    def write(self):
        self.recovery_file.write_text(json.dumps(self.recovery))
        self.p["recovery_review_manifest_sha256"]=sha(self.recovery_file.read_bytes())
        self.data["recovery_review_manifest_sha256"]=self.p["recovery_review_manifest_sha256"]
        self.m.write_text(json.dumps(self.data));self.p["manifest_sha256"]=sha(self.m.read_bytes())
        self.policy.write_text(json.dumps(self.p))
    def inspect(self):return self.r.inspect(self.p["commit"],self.p["manifest_sha256"])
    def sign(self,domain):
        k=Ed25519PrivateKey.generate()
        pub=k.public_key().public_bytes(Encoding.PEM,PublicFormat.SubjectPublicKeyInfo)
        (self.root/"gold-release-review.pub").write_bytes(pub);self.p["public_key_sha256"]=sha(pub);self.write()
        (self.stage/"composite-review-manifest.sig").write_bytes(k.sign(domain+self.m.read_bytes()))
    def test_register_composite(self):
        r=self.r.register(self.p["commit"],self.p["manifest_sha256"])
        self.assertTrue(r["registered"]);self.assertTrue(r["integrity_verified"])
        self.assertFalse(r["deployment_authorized"]);self.assertFalse(r["signature_verified"])
    def test_original_review_tampered(self):
        self.recovery_file.write_text("{}")
        with self.assertRaises(ValueError):self.inspect()
    def test_recovery_inventory_change(self):
        self.recovery["sha256"]["recover_trading/other.py"]=sha(b"bad");self.write()
        with self.assertRaises(ValueError):self.inspect()
    def test_recovery_blob_not_preserved(self):
        name=next(iter(PATCH_PATHS));self.data["sha256"][name]=sha(b"bad");self.write()
        with self.assertRaises(ValueError):self.inspect()
    def test_overlay_tampered(self):
        (self.c/next(iter(OVERLAY_PATHS))).write_bytes(b"bad")
        with self.assertRaises(ValueError):self.inspect()
    def test_extra_overlay_path_denied(self):
        self.p["runtime_overlay_blobs"]["recover_trading/other.py"]=blob(b"old");self.write()
        with self.assertRaises(ValueError):self.inspect()
    def test_wrong_composite_binding(self):
        self.data["runtime_overlay_commit"]="c"*40;self.write()
        with self.assertRaises(ValueError):self.inspect()
    def test_composite_signature(self):
        self.sign(COMPOSITE_DOMAIN)
        self.assertTrue(self.inspect()["signature_verified"]);self.assertFalse(self.inspect()["deployment_authorized"])
    def test_legacy_signature_rejected(self):
        self.sign(DOMAIN);self.assertFalse(self.inspect()["signature_verified"])
    def test_unlisted_file_rejected(self):
        (self.c/"extra.py").write_text("x")
        with self.assertRaises(ValueError):self.inspect()
