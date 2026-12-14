"""Offline V2.3 transition identity and predecessor compatibility tests."""
import copy,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import gold_release_registry as g
import gold_amendment_transition as t
import gold_release_switch as selector
import gold_reporting_session as reporting
import vm_release

class PredecessorTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        cfg=json.loads((Path(__file__).resolve().parents[1]/'research/gold_v23/release_config.example.json').read_bytes())['model']
        config=dict(version='gold-v23-operational.1',environment='delta_india_demo',
                    symbol='XAUTUSD',account_id='12345',product_id=777,model=cfg)
        self.p=dict(version=4,symbol='XAUTUSD',environment='demo',commit='2'*40,
            manifest_sha256='2'*64,base_release=selector.release_name(g.V23_BASE_COMMIT),
            base_composite_commit=g.V23_BASE_COMMIT,base_manifest_sha256=g.V23_BASE_MANIFEST,
            public_key_sha256=None,operating_configuration=config,
            configuration_sha256=g.sha(json.dumps(config,sort_keys=True,separators=(',',':')).encode()),
            patch_blobs={'research/gold_v23/'+n:'3'*40 for n in
                ('operational_entry.py','operational_runtime.py','demo_execution.py','strategy_control.py','live_tape.py')})
        self.prior=copy.deepcopy(self.p);self.prior.update(commit='1'*40,manifest_sha256='1'*64)
        self.p['predecessor']=dict(commit='1'*40,manifest_sha256='1'*64,
            admin_commit='4'*40,admin_manifest_sha256='4'*64,sequence=7)

    def test_transition_source_is_not_integrity_base(self):
        self.assertEqual(g.transition_prior(self.p),('1'*40,'1'*64))
        self.assertEqual(g.transition_prior(self.prior),(g.V23_BASE_COMMIT,g.V23_BASE_MANIFEST))
        self.assertEqual(reporting.reporting_origin(self.p),reporting.reporting_origin(self.prior))

    def test_predecessor_binding_is_exact(self):
        for key,value in (('commit',self.p['commit']),('commit',g.V23_BASE_COMMIT),
                          ('manifest_sha256',self.p['manifest_sha256']),
                          ('admin_commit','bad'),('sequence',True),('sequence',0)):
            p=copy.deepcopy(self.p);p['predecessor'][key]=value
            with self.subTest(key=key,value=value),self.assertRaises((ValueError,PermissionError)):
                g.validate_v23_policy(p,p['commit'],p['manifest_sha256'])
        p=copy.deepcopy(self.p);p['predecessor']['extra']=True
        with self.assertRaises(ValueError):g.validate_v23_policy(p,p['commit'],p['manifest_sha256'])

    def test_both_exact_v23_selectors_and_no_arbitrary_release(self):
        path=self.root/'policy.json';path.write_text(json.dumps(self.p))
        original=g.v23_scope
        def scope(c,m):return original(c,m,policy_path=path,trust=lambda x:x)
        with patch.object(g,'v23_scope',side_effect=scope):
            for p in (self.p,self.prior):
                raw=selector.render(self.root,selector.release_name(p['commit']),p['commit'],p['manifest_sha256'])
                self.assertIn(b'research.gold_v23.operational_entry',raw)
                self.assertIn(b'ReadWritePaths=/var/lib/recover-trading/gold-v23-execution',raw)
            self.assertFalse(scope('9'*40,'9'*64))
            self.assertFalse(scope(self.prior['commit'],self.p['manifest_sha256']))
            self.assertFalse(scope(g.V23_BASE_COMMIT,g.V23_BASE_MANIFEST))

    def verify_fixture(self,*,unsigned=False,wrong_config=False,wrong_record=False,changed_storage=False):
        keyroot=self.root/'keys';keyroot.mkdir();(keyroot/'release.pub').write_bytes(b'k'*32)
        registry=self.root/'gold-release-registry';registry.mkdir()
        record={k:self.prior[k] for k in ('commit','manifest_sha256','base_manifest_sha256')}
        if wrong_record:record['manifest_sha256']='9'*64
        (registry/(self.prior['commit']+'.json')).write_text(json.dumps(record))
        for p in (self.prior,self.p):
            directory=self.root/selector.release_name(p['commit'])/'research/gold_v23'
            directory.mkdir(parents=True)
            for name in ('demo_execution.py','execution_contract.py','strategy_control.py','live_tape.py'):
                (directory/name).write_text('unchanged')
        if changed_storage:
            (directory/'strategy_control.py').write_text('changed')
        prior=copy.deepcopy(self.prior)
        if wrong_config:
            prior['operating_configuration']['account_id']='99999'
            prior['configuration_sha256']=g.sha(json.dumps(prior['operating_configuration'],sort_keys=True,separators=(',',':')).encode())
        with patch.object(vm_release,'KEYS',keyroot), \
             patch.object(vm_release,'CONSOLIDATED_CANDIDATES',self.root/'admin'), \
             patch('gold_package_binding.bound_policy',return_value=(
                 dict(signature_verified=not unsigned,manifest_sha256='4'*64),prior)), \
             patch.object(g,'verify_v23_package',return_value=(b'fixture',174,296)) as verify:
            result=t.verified_v23_predecessor(self.p,root=self.root,registry_root=self.root,
                trust=lambda p:p,directory=lambda p:p)
            self.assertEqual(verify.call_count,2)
            return result

    def test_verified_predecessor_requires_both_inventories(self):
        self.assertEqual(self.verify_fixture(),self.prior)
    def test_unsigned_envelope_rejected(self):
        with self.assertRaisesRegex(PermissionError,'envelope unverified'):self.verify_fixture(unsigned=True)
    def test_wrong_configuration_rejected(self):
        with self.assertRaisesRegex(PermissionError,'configuration or integrity base differs'):self.verify_fixture(wrong_config=True)
    def test_wrong_registration_rejected(self):
        with self.assertRaisesRegex(PermissionError,'registration unverified'):self.verify_fixture(wrong_record=True)
    def test_changed_storage_code_rejected(self):
        with self.assertRaisesRegex(PermissionError,'persistent storage code differs'):self.verify_fixture(changed_storage=True)

if __name__=='__main__':unittest.main()
