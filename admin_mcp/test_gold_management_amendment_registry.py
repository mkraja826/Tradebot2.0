import json,pathlib,tempfile,shutil,unittest
from unittest.mock import patch
from gold_release_registry import Registry,validate_policy,verify_amendment_package,sha

from gold_amendment_fixture import fixture_root
HERE=fixture_root()
P=json.loads((HERE/"gold-amendment-policy.candidate.json").read_text())
class Amendment(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=pathlib.Path(self.temp.name)
        self.base=self.root/"releases"/P["base_release"]
        self.stage=self.root/"review"/P["commit"]
        self.candidate=self.stage/"package"
        shutil.copytree(HERE/"fixture/base",self.base)
        shutil.copytree(HERE/"fixture/candidate",self.candidate)
        (self.root/"gold-release-registry").mkdir()
        self.policy=self.root/"policy.json"
        self.policy.write_text(json.dumps(P))
        self.r=Registry(self.root,self.policy,self.base.parent,self.stage.parent,trust=lambda p:p,directory=lambda p:p,admin_binding_policy=self.root/"absent.json")
    def tearDown(self):
        self.temp.cleanup()
    def inspect(self):
        return self.r.inspect(P["commit"],P["manifest_sha256"])
    def test_exact_actual_candidate(self):
        r=self.inspect()
        self.assertEqual((r["baseline_files"],r["candidate_files"]),(165,166))
        self.assertTrue(r["integrity_verified"])
        for k in ("signature_verified","registered","independent_review_verified","deployment_authorized"):
            self.assertFalse(r[k])
    def test_unlisted_prior_module_rejected(self):
        (self.base/'recover_trading/unreviewed.py').write_text('pass\n')
        with self.assertRaises(ValueError):self.inspect()
    def test_prior_symlink_rejected(self):
        (self.base/'unexpected').symlink_to(self.base/'recover_trading')
        with self.assertRaises(ValueError):self.inspect()
    def test_existing_envelope_dispatch(self):
        with patch("gold_release_registry.admin_envelope_verified",return_value=True) as verified:
            r=self.inspect()
            self.assertTrue(r["signature_verified"])
            self.assertFalse(r["deployment_authorized"])
            self.assertFalse(r["independent_review_verified"])
            verified.assert_called_once()
            self.assertEqual(verified.call_args.args[0],P)
    def test_signature_failure_not_authorized(self):
        with patch("gold_release_registry.admin_envelope_verified",side_effect=PermissionError("wrong envelope")):
            with self.assertRaises(PermissionError):self.inspect()
    def test_wrong_digest(self):
        with self.assertRaises(PermissionError):self.r.inspect(P["commit"],"0"*64)
    def test_wrong_commit(self):
        with self.assertRaises(PermissionError):self.r.inspect("0"*40,P["manifest_sha256"])
    def test_policy_scope(self):
        with self.assertRaises(ValueError):validate_policy(dict(P,environment="live"),P["commit"],P["manifest_sha256"])
    def test_wrong_baseline(self):
        with self.assertRaises(ValueError):validate_policy(dict(P,base_release="gold-v21-management-window-05"),P["commit"],P["manifest_sha256"])
    def test_unapproved_extra_patch(self):
        with self.assertRaises(ValueError):validate_policy(dict(P,patch_blobs=dict(P["patch_blobs"],**{"recover_trading/broker.py":"a"*40})),P["commit"],P["manifest_sha256"])
    def test_new_key_rejected(self):
        with self.assertRaises(ValueError):validate_policy(dict(P,public_key_sha256="0"*64),P["commit"],P["manifest_sha256"])
    def test_tampered_base(self):
        (self.base/"recover_trading/broker.py").write_text("bad")
        with self.assertRaises(ValueError):self.inspect()
    def test_tampered_candidate(self):
        (self.candidate/"recover_trading/broker.py").write_text("bad")
        with self.assertRaises(ValueError):self.inspect()
    def test_extra_file(self):
        (self.candidate/"extra.py").write_text("bad")
        with self.assertRaises(ValueError):self.inspect()
    def test_missing_file(self):
        (self.candidate/"tests/test_gold_v21_management_short_window.py").unlink()
        with self.assertRaises(FileNotFoundError):self.inspect()
    def test_symlink(self):
        (self.candidate/"extra.py").symlink_to("recover_trading/broker.py")
        with self.assertRaises(ValueError):self.inspect()
    def test_registration_disposable_only(self):
        r=self.r.register(P["commit"],P["manifest_sha256"])
        self.assertTrue(r["registered"])
        self.assertFalse(r["signature_verified"])
        self.assertFalse(r["deployment_authorized"])
