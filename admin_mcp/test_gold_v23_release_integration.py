"""Unsigned exact-commit release fixtures; never install, authorize or trade."""
import copy,hashlib,importlib.util,json,shutil,tarfile,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import gold_release_registry as registry
from gold_release_registry import validate_policy,verify_amendment_package,blob,sha
from gold_reporting_session import reporting_origin
from gold_release_switch import runtime_argv,PYTHON,render,release_name
from gold_control_client import checks_for,binding

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('v23_existing_builder',ROOT/'releases/gold-v22/package_review.py')
pack=importlib.util.module_from_spec(spec);spec.loader.exec_module(pack)

class V23ReleaseIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch=tempfile.TemporaryDirectory();cls.addClassCleanup(cls.scratch.cleanup)
        cls.root=Path(cls.scratch.name)
        from research.gold_v23.operational_entry import VERSION
        cfg=json.loads((ROOT/'research/gold_v23/release_config.example.json').read_bytes())['model']
        cls.config=dict(version=VERSION,environment='delta_india_demo',symbol='XAUTUSD',account_id='12345',product_id=777,model=cfg)
        raw=json.dumps(cls.config,sort_keys=True,separators=(',',':')).encode()
        built=pack.build_v23(ROOT,cls.root/'v23',raw)
        pack.build_operational(ROOT,cls.root/'v22',commit=registry.V23_BASE_COMMIT)
        for folder in ('v22','v23'):
            target=cls.root/(folder+'-package');target.mkdir()
            with tarfile.open(cls.root/folder/('gold-'+folder+'-runtime.tar')) as archive:
                for m in archive:
                    assert m.isfile()
                    p=target/m.name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(archive.extractfile(m).read())
        manifest=json.loads((cls.root/'v23'/'gold-v23-runtime-manifest.json').read_bytes())
        old=json.loads((cls.root/'v22-package'/'gold-v22-runtime-manifest.json').read_bytes())['sha256']
        cls.policy=dict(version=4,symbol='XAUTUSD',environment='demo',commit=built['source_commit'],manifest_sha256=built['manifest_sha256'],
            base_release='gold-v21-consolidated-'+registry.V23_BASE_COMMIT,base_composite_commit=registry.V23_BASE_COMMIT,
            base_manifest_sha256=registry.V23_BASE_MANIFEST,public_key_sha256=None,operating_configuration=cls.config,
            configuration_sha256=sha(raw),patch_blobs={n:blob((cls.root/'v23-package'/n).read_bytes()) for n in set(manifest['sha256'])-set(old)})
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.candidate=Path(self.temp.name)/'candidate';shutil.copytree(self.root/'v23-package',self.candidate)
        self.p=copy.deepcopy(self.policy)
    def verify(self):
        return verify_amendment_package(self.root/'v22-package',self.candidate,self.p,trust=lambda p:p)
    def test_exact_inventory_preserves_all_deployed_files(self):
        raw,before,after=self.verify();self.assertEqual(before,174);self.assertGreater(after,before)
        self.assertEqual(sha(raw),self.p['manifest_sha256'])
    def test_unlisted_payload_rejected(self):
        (self.candidate/'unlisted.py').write_text('pass')
        with self.assertRaises(ValueError):self.verify()
    def test_deployed_source_change_rejected(self):
        (self.candidate/'recover_trading/broker.py').write_text('pass')
        with self.assertRaises(ValueError):self.verify()
    def test_operational_source_change_rejected(self):
        (self.candidate/'research/gold_v23/operational_entry.py').write_text('pass')
        with self.assertRaises(ValueError):self.verify()
    def test_source_object_change_rejected(self):
        self.p['patch_blobs']['research/gold_v23/operational_entry.py']='f'*40
        with self.assertRaises(ValueError):self.verify()
    def test_scope_and_rollback_identity_cannot_change(self):
        for field,value in (('version',True),('environment','production'),('symbol','BTCUSD'),('base_composite_commit','a'*40),('base_manifest_sha256','b'*64),('public_key_sha256','c'*64)):
            p=copy.deepcopy(self.p);p[field]=value
            with self.subTest(field=field),self.assertRaises((ValueError,PermissionError)):
                validate_policy(p,p['commit'],p['manifest_sha256'])
    def test_configuration_is_exact_public_and_digest_bound(self):
        for key,val in (('api_key','fixture'),('account_id','0'),('environment','production')):
            p=copy.deepcopy(self.p);p['operating_configuration'][key]=val
            with self.subTest(key=key),self.assertRaises(ValueError):validate_policy(p,p['commit'],p['manifest_sha256'])
        self.p['operating_configuration']['model']['leverage']=10
        with self.assertRaises(ValueError):validate_policy(self.p,self.p['commit'],self.p['manifest_sha256'])
    def test_no_new_signing_key_or_unsigned_authority(self):
        path=Path(self.temp.name)/'policy.json';path.write_text(json.dumps(self.p))
        with patch.object(registry,'POLICY',path):
            # A disposable user-owned policy is intentionally not production trust.
            self.assertTrue(registry.v23_scope(self.p['commit'],self.p['manifest_sha256'],trust=lambda p:p))
            self.assertFalse(registry.v23_scope('a'*40,self.p['manifest_sha256'],trust=lambda p:p))
    def test_exact_selector_and_warning_only_reporting_checks(self):
        original=registry.v23_scope
        path=Path(self.temp.name)/'policy.json';path.write_text(json.dumps(self.p))
        def scope(c,m):return original(c,m,policy_path=path,trust=lambda p:p)
        with patch.object(registry,'v23_scope',side_effect=scope):
            args=runtime_argv(self.p['commit'],self.p['manifest_sha256'])
            self.assertEqual(args[:4],(PYTHON,'-m','research.gold_v23.operational_entry','--execute-demo'))
            rendered=render(Path('/opt/recover-gold/releases'),release_name(self.p['commit']),self.p['commit'],self.p['manifest_sha256'])
            self.assertIn(b'research.gold_v23.operational_entry',rendered)
            for action in ('gold_resume','gold_postdeploy_verify'):
                checks=checks_for(binding(action,self.p['commit'],self.p['manifest_sha256']))
                self.assertNotIn('journal_consistency',checks);self.assertNotIn('reconciled',checks)
            self.assertIn('recover_trading.gold_v2_mark_runtime',runtime_argv(registry.V23_BASE_COMMIT,registry.V23_BASE_MANIFEST))
    def test_original_reporting_epoch_is_inherited(self):
        self.assertEqual(reporting_origin(self.p),reporting_origin(registry.VOLATILITY_ADVISORY_REVIEW_POLICY))
