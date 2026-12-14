import hashlib,json,pathlib,tempfile,unittest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from gold_release_registry import Registry,DOMAIN,blob,sha,signature_verified,PATCH_PATHS
from host_operation_spec import validate

class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.root=pathlib.Path(self.t.name)
        self.base=self.root/"releases"/"gold-v21-old";self.stage=self.root/"review"/("a"*40)
        self.c=self.stage/"package";self.policy=self.root/"policy.json"
        for d in (self.base,self.c,self.root/"gold-release-registry"):d.mkdir(parents=True)
        self.before={};self.after={}
        for path in sorted(PATCH_PATHS|{"recover_trading/other.py"}):
            if not path.startswith("tests/"):
                f=self.base/path;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(b"old")
                self.before[path]=sha(b"old")
            f=self.c/path;f.parent.mkdir(parents=True,exist_ok=True)
            f.write_bytes(b"new" if path in PATCH_PATHS else b"old")
            self.after[path]=sha(f.read_bytes())
        old=self.base/"management-window-manifest.json";old.write_text(json.dumps({"sha256":self.before}))
        self.m=self.c/"review-manifest.json"
        self.p={"version":1,"symbol":"XAUTUSD","environment":"demo","commit":"a"*40,"manifest_sha256":"","base_release":self.base.name,"base_manifest_sha256":sha(old.read_bytes()),"patch_blobs":{p:blob((self.c/p).read_bytes()) for p in PATCH_PATHS},"public_key_sha256":None}
        self.data={"state":"unsigned_review_only","symbol":"XAUTUSD","scope":"demo_only","base_release":self.p["base_release"],"base_manifest_sha256":self.p["base_manifest_sha256"],"patch_commit":self.p["commit"],"patch_blobs":self.p["patch_blobs"],"deployment_authorized":False,"signature_verified":False,"sha256":self.after}
        self.write()
        self.r=Registry(self.root,self.policy,self.base.parent,self.stage.parent,trust=lambda p:p,directory=lambda p:p)
    def tearDown(self):self.t.cleanup()
    def write(self):
        self.m.write_text(json.dumps(self.data));self.p["manifest_sha256"]=sha(self.m.read_bytes())
        self.policy.write_text(json.dumps(self.p))
    def inspect(self):return self.r.inspect(self.p["commit"],self.p["manifest_sha256"])
    def register(self):return self.r.register(self.p["commit"],self.p["manifest_sha256"])
    def test_register_and_replay(self):
        self.assertFalse(self.inspect()["registered"])
        self.assertEqual(self.register()["execution_effect"],"review_candidate_registered")
        r=self.register();self.assertTrue(r["registered"]);self.assertFalse(r["deployment_authorized"]);self.assertEqual(r["execution_effect"],"none")
    def test_tampered_file(self):
        (self.c/"recover_trading/other.py").write_bytes(b"changed")
        with self.assertRaises(ValueError):self.inspect()
    def test_wrong_commit(self):
        with self.assertRaises(PermissionError):self.r.inspect("b"*40,self.p["manifest_sha256"])
    def test_unlisted_file(self):
        (self.c/"extra").write_text("extra")
        with self.assertRaises(ValueError):self.inspect()
    def test_invalid_scope(self):
        self.data["scope"]="live";self.write()
        with self.assertRaises(ValueError):self.inspect()
    def test_signed_but_not_authorized(self):
        k=Ed25519PrivateKey.generate();public=k.public_key().public_bytes(Encoding.PEM,PublicFormat.SubjectPublicKeyInfo)
        (self.root/"gold-release-review.pub").write_bytes(public)
        self.p["public_key_sha256"]=sha(public);self.write()
        (self.stage/"review-manifest.sig").write_bytes(k.sign(DOMAIN+self.m.read_bytes()))
        r=self.register();self.assertTrue(r["signature_verified"]);self.assertFalse(r["deployment_authorized"]);self.assertFalse(r["independent_review_verified"])
    def test_invalid_signature(self):
        k=Ed25519PrivateKey.generate();public=k.public_key().public_bytes(Encoding.PEM,PublicFormat.SubjectPublicKeyInfo)
        self.assertFalse(signature_verified(b"m",k.sign(b"m"),public,{"public_key_sha256":sha(public)}))
    def test_invalid_arguments(self):
        with self.assertRaises(ValueError):validate("gold_release_register",{"commit_sha":"a"*40,"manifest_sha256":"bad"})
        with self.assertRaises(ValueError):validate("gold_release_register",{"commit_sha":"a"*40,"manifest_sha256":"b"*64,"path":"/tmp"})

class VolatilitySuccessorProfileTests(unittest.TestCase):
    def test_binding_and_exact_profile(self):
        from gold_release_registry import (VOLATILITY_ADVISORY_REVIEW_POLICY,
            SIX_STRATEGY_REVIEW_POLICY,validate_policy,v22_scope)
        p=VOLATILITY_ADVISORY_REVIEW_POLICY
        binding=json.loads((pathlib.Path(__file__).parent/"GOLD-REVIEW-BINDING.json").read_bytes())
        self.assertEqual(binding["gold_policy"],p)
        self.assertEqual(p["base_composite_commit"],SIX_STRATEGY_REVIEW_POLICY["commit"])
        self.assertEqual(p["base_manifest_sha256"],SIX_STRATEGY_REVIEW_POLICY["manifest_sha256"])
        self.assertEqual(validate_policy(p,p["commit"],p["manifest_sha256"]),p)
        self.assertTrue(v22_scope(p["commit"],p["manifest_sha256"]))

    def test_changed_profile_rejected(self):
        from copy import deepcopy
        from gold_release_registry import VOLATILITY_ADVISORY_REVIEW_POLICY,validate_policy
        p=VOLATILITY_ADVISORY_REVIEW_POLICY
        for field,value in (("environment","live"),("manifest_sha256","0"*64),
                ("public_key_sha256","1"*64),("base_manifest_sha256","2"*64)):
            q=deepcopy(p);q[field]=value
            with self.subTest(field=field),self.assertRaises((ValueError,PermissionError)):
                validate_policy(q,p["commit"],p["manifest_sha256"])
        q=deepcopy(p);q["patch_blobs"]["recover_trading/gold_v2_mark_model.py"]="0"*40
        with self.assertRaises(ValueError):
            validate_policy(q,p["commit"],p["manifest_sha256"])
