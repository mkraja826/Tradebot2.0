"""Disposable configuration publication; signing/console/service reads are fixtures."""
from contextlib import nullcontext
import json
import os
import stat
from types import SimpleNamespace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
import gold_operational_provision as provision
import test_gold_composite_registry as registry_fixture
from gold_release_registry import verify_composite_package
from gold_runtime_gate import canonical

C='a'*40;M='b'*64;G='c'*40;GM='d'*64
class ProvisionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.control=self.root/'control';self.releases=self.root/'releases'
        self.stage=self.root/'stage';self.units=self.root/'units';self.etc=self.root/'etc'
        for path in (self.releases,self.stage,self.units,self.etc):path.mkdir()
        self.policy=dict(commit=G,manifest_sha256=GM,base_release=provision.BASELINE)
        self.files={self.etc/'policy.json':b'new-policy',self.etc/'admin.json':b'new-admin',
            self.units/provision.UNITS[0]:b'new-service',self.units/provision.UNITS[1]:b'new-socket'}
        self.old=next(iter(self.files));self.old.write_bytes(b'prior-policy');self.old.chmod(0o600)
        self.gold=dict(LoadState='loaded',ActiveState='active',SubState='running',MainPID='123',NRestarts='0',
            ControlPID='0',WorkingDirectory=str(self.releases/provision.BASELINE),NeedDaemonReload='no')
        self.other=dict(LoadState='not-found',ActiveState='inactive',MainPID='0',ControlPID='0')
        dashboard=self.root/'dashboard';(dashboard/'src/tradebot').mkdir(parents=True)
        self.dashboard=dict(LoadState='loaded',ActiveState='active',MainPID='456',ControlPID='0',WorkingDirectory=str(dashboard))
        self.inputs=Mock(return_value=(self.policy,dict(review_sha256='e'*64),self.files))
        self.materialize=Mock();self.register=Mock()
        replacements=dict(ROOT=self.control,BASE_ROOT=self.releases,STAGING_ROOT=self.stage,SYSTEMD=self.units,
            inputs=self.inputs,materialize=self.materialize,trusted=lambda p:p,protected_directory=lambda p:p,
            unit_state=lambda name:dict(self.gold if name==provision.UNIT else self.dashboard if name==provision.DASHBOARD_UNIT else self.other),
            DASHBOARD=dashboard/'src/tradebot/dashboard_export_adapter.py',
            Registry=Mock(return_value=Mock(register=self.register)))
        for name,value in replacements.items():
            p=patch.object(provision,name,value);p.start();self.addCleanup(p.stop)
        for name,value in (('root_console',Mock()),('activation_lock',lambda:nullcontext())):
            p=patch.object(provision,name,value);p.start();self.addCleanup(p.stop)
        self.bounded=patch.object(provision,'bounded',side_effect=lambda path,limit:path.read_bytes())
        self.bounded.start();self.addCleanup(self.bounded.stop)
    def plan(self):return provision.plan(C,7,M)
    def apply(self,plan=None):
        plan=self.plan() if plan is None else plan
        return provision.apply(C,7,M,provision.package._sha(canonical(plan)))
    def test_backups_precede_publication_and_gold_is_unchanged(self):
        gold=dict(self.gold);result=self.apply()
        self.assertEqual(result['execution_effect'],'operational_and_reporting_files_only')
        self.assertFalse(result['daemon_started']);self.assertFalse(result['trading_authorized'])
        record=self.control/'provisioning'/result['plan_sha256']
        inventory=json.loads((record/'backups.json').read_bytes())
        old=inventory[str(self.old)]
        self.assertEqual((record/old['file']).read_bytes(),b'prior-policy');self.assertEqual(old['metadata']['mode'],0o600)
        for path,raw in self.files.items():self.assertEqual(path.read_bytes(),raw)
        self.assertEqual(self.gold,gold);self.register.assert_called_once_with(G,GM)
        self.assertEqual((self.control/'receipts.sqlite').stat().st_mode&0o777,0o600)
    def test_importing_apply_does_not_bypass_console_requirement(self):
        provision.root_console.side_effect=PermissionError('real console required')
        with self.assertRaises(PermissionError):self.apply()
        self.assertEqual(self.old.read_bytes(),b'prior-policy');self.assertFalse(self.control.exists())
    def test_changed_plan_never_publishes(self):
        plan=self.plan();self.old.write_bytes(b'changed outside provisioning')
        with self.assertRaises(PermissionError):self.apply(plan)
        self.assertFalse(self.control.exists());self.materialize.assert_not_called()
    def test_backups_retained_and_uncertain_claim_cannot_replay(self):
        def fail_after_backup(policy):
            records=list((self.control/'provisioning').iterdir())
            self.assertEqual(len(records),1)
            self.assertTrue((records[0]/'backups.json').exists())
            raise OSError('synthetic copy failure')
        self.materialize.side_effect=fail_after_backup
        plan=self.plan()
        with self.assertRaises(OSError):self.apply(plan)
        with self.assertRaises(FileExistsError):self.apply(plan)
        self.materialize.assert_called_once();self.assertEqual(self.old.read_bytes(),b'prior-policy')
    def test_active_backend_is_not_reconfigured(self):
        self.other.update(ActiveState='active',MainPID='456')
        with self.assertRaises(PermissionError):self.plan()
        self.materialize.assert_not_called()
    def test_inactive_socket_does_not_require_service_only_pid_properties(self):
        def state(name):
            if name==provision.UNIT:return dict(self.gold)
            if name==provision.DASHBOARD_UNIT:return dict(self.dashboard)
            if name.endswith('.socket'):return dict(LoadState='not-found',ActiveState='inactive',SubState='dead')
            return dict(self.other)
        with patch.object(provision,'unit_state',side_effect=state):
            self.assertFalse(self.plan()['target_present'])
    def test_v23_upgrade_plan_distinguishes_integrity_base_and_immediate_predecessor(self):
        previous=dict(commit='1'*40,manifest_sha256='2'*64)
        self.policy.update(version=4,base_composite_commit='3'*40,base_manifest_sha256='4'*64)
        prior=self.releases/provision.release_name(previous['commit'])
        prior.mkdir();self.gold.update(WorkingDirectory=str(prior),ActiveState='inactive',SubState='dead',MainPID='0')
        namespace=self.root/'existing-v23';namespace.mkdir()
        gate={'paused':True,'generation':7,'state_digest':'5'*64}
        with patch.object(provision.v23_namespace,'DATA',namespace), \
                patch.object(provision,'v23_previous_binding',return_value=(previous,{})), \
                patch.object(provision,'v23_upgrade_boundary',return_value=gate), \
                patch.object(provision.v23_namespace,'reuse_plan',return_value={'mode':'reuse_existing'}) as reuse, \
                patch.object(provision.v23_namespace,'plan') as initialize, \
                patch.object(provision.v23_namespace,'provision') as create, \
                patch.object(provision.v23_namespace,'preserve_existing') as preserve, \
                patch.object(provision.v23_namespace,'verify_config_access'), \
                patch('gold_amendment_transition.verified_v23_predecessor',return_value=previous):
            plan=self.plan()
            reuse.assert_called_once_with(self.policy,previous,prior)
            initialize.assert_not_called()
            self.assertEqual(plan['v23_namespace']['mode'],'reuse_existing')
            transition=plan['v23_transition']
            self.assertEqual(transition['integrity_base_commit'],'3'*40)
            self.assertEqual(transition['predecessor_commit'],previous['commit'])
            self.assertEqual(transition['predecessor_manifest'],previous['manifest_sha256'])
            self.assertEqual(transition['candidate_commit'],G)
            self.assertTrue(transition['backend_transition_ready'])
            self.assertEqual(transition['predecessor_gate'],gate)
            result=self.apply(plan)
            self.materialize.assert_called_once_with(self.policy)
            self.register.assert_called_once_with(G,GM)
            create.assert_not_called()
            preserve.assert_called_once()
            self.assertEqual(preserve.call_args.args[:4],(self.policy,previous,prior,plan['v23_namespace']))
            self.assertFalse(result['trading_authorized'])
            self.assertFalse(result['engine_changed'])
            self.assertEqual(self.old.read_bytes(),b'new-policy')

    def test_upgrade_boundary_rejects_running_predecessor_and_changed_storage(self):
        previous=dict(commit='1'*40,manifest_sha256='2'*64,patch_blobs={
            'research/gold_v23/'+n:'3'*40 for n in
            ('demo_execution.py','execution_contract.py','strategy_control.py','live_tape.py','strategy_memory.py','operational_learning.py')})
        self.policy['patch_blobs']=dict(previous['patch_blobs'])
        self.gold['WorkingDirectory']=str(self.releases/provision.release_name(previous['commit']))
        with self.assertRaisesRegex(PermissionError,'stopped V2.3 predecessor'):
            provision.v23_upgrade_boundary(self.policy,previous,self.gold)
        self.gold.update(ActiveState='inactive',SubState='dead',MainPID='0')
        with patch('gold_runtime_gate.EntryGate') as gate:
            gate.return_value.observe.return_value={'paused':False}
            with self.assertRaisesRegex(PermissionError,'paused V2.3 predecessor'):
                provision.v23_upgrade_boundary(self.policy,previous,self.gold)
            gate.return_value.observe.return_value={'paused':True}
            self.policy['patch_blobs']['research/gold_v23/live_tape.py']='4'*40
            with self.assertRaisesRegex(PermissionError,'persistent storage code differs'):
                provision.v23_upgrade_boundary(self.policy,previous,self.gold)

    def test_v23_existing_namespace_rejects_wrong_selected_predecessor(self):
        previous=dict(commit='1'*40,manifest_sha256='2'*64)
        self.policy.update(version=4,base_composite_commit='3'*40,base_manifest_sha256='4'*64)
        namespace=self.root/'existing-v23';namespace.mkdir()
        with patch.object(provision.v23_namespace,'DATA',namespace), \
                patch.object(provision,'v23_previous_binding',return_value=(previous,{})), \
                patch.object(provision.v23_namespace,'reuse_plan') as reuse:
            with self.assertRaisesRegex(PermissionError,'recognized stable Gold runtime required'):
                self.plan()
            reuse.assert_not_called()

    def test_moving_gold_is_not_a_stable_plan(self):
        self.gold['ControlPID']='456'
        with self.assertRaises(PermissionError):self.plan()
    def test_moving_or_unrecognized_dashboard_is_not_a_stable_plan(self):
        self.dashboard['ControlPID']='987'
        with self.assertRaises(PermissionError):self.plan()
        self.dashboard.update(ControlPID='0',WorkingDirectory=str(self.root))
        with self.assertRaises(PermissionError):self.plan()
    def test_dashboard_overlay_requires_exact_baseline_or_identical_signed_payload(self):
        path=provision.DASHBOARD;path.write_bytes(b'prior-adapter')
        payload={'gold_dashboard_adapter_payload.py':b'reviewed-adapter','gold_reporting_snapshot.py':b'reviewed-helper'}
        with patch.object(provision,'DASHBOARD_ALIAS',path),patch.object(provision,'DASHBOARD_BASE_SHA',provision.package._sha(b'prior-adapter')):
            overlay=provision.dashboard_files(payload);self.assertEqual(overlay[path],b'reviewed-adapter')
            path.write_bytes(b'unreviewed-owner-change')
            with self.assertRaises(PermissionError):provision.dashboard_files(payload)
            path.write_bytes(b'reviewed-adapter');helper=path.with_name('gold_reporting_snapshot.py');helper.write_bytes(b'unreviewed-helper')
            with self.assertRaises(PermissionError):provision.dashboard_files(payload)
    def test_helper_migration_accepts_only_absent_pinned_prior_or_signed_current(self):
        path=provision.DASHBOARD;path.write_bytes(b'reviewed-adapter')
        helper=path.with_name('gold_reporting_snapshot.py')
        payload={'gold_dashboard_adapter_payload.py':b'reviewed-adapter','gold_reporting_snapshot.py':b'reviewed-helper'}
        with patch.object(provision,'DASHBOARD_ALIAS',path),patch.object(provision,'DASHBOARD_HELPER_BASE_SHA',provision.package._sha(b'prior-signed-helper')):
            for content in (None,b'prior-signed-helper',b'reviewed-helper'):
                with self.subTest(content=content):
                    if content is not None:helper.write_bytes(content)
                    self.assertEqual(provision.dashboard_files(payload)[helper],b'reviewed-helper')
            for content in (b'prior-signed-helper modified',b'unexpected'):
                helper.write_bytes(content)
                with self.assertRaisesRegex(PermissionError,'unexpected dashboard reporting helper'):
                    provision.dashboard_files(payload)
    def test_helper_migration_preserves_trust_and_hardlink_checks(self):
        path=provision.DASHBOARD;path.write_bytes(b'adapter');helper=path.with_name('gold_reporting_snapshot.py');helper.write_bytes(b'prior')
        payload={'gold_dashboard_adapter_payload.py':b'adapter','gold_reporting_snapshot.py':b'new'}
        with patch.object(provision,'DASHBOARD_ALIAS',path),patch.object(provision,'DASHBOARD_HELPER_BASE_SHA',provision.package._sha(b'prior')):
            def trust(candidate):
                if candidate==helper:raise PermissionError('unsafe owner, mode or symlink')
                return candidate
            with patch.object(provision,'trusted',side_effect=trust):
                with self.assertRaises(PermissionError):provision.dashboard_files(payload)
            os.link(helper,self.root/'linked-helper')
            with self.assertRaisesRegex(PermissionError,'protected bounded configuration required'):
                provision.dashboard_files(payload)
    def test_postcondition_pid_change_is_not_a_success_receipt(self):
        self.register.side_effect=lambda *a:self.gold.update(MainPID='999')
        with self.assertRaises(RuntimeError):self.apply()
        record=next((self.control/'provisioning').iterdir())
        self.assertTrue((record/'backups.json').exists());self.assertFalse((record/'result.json').exists())

class ProtectedHelperTests(unittest.TestCase):
    def test_actual_trust_guard_rejects_unsafe_helper_metadata_and_ancestors(self):
        helper=Path('/protected/dashboard/gold_reporting_snapshot.py')
        directory=dict(st_uid=0,st_gid=0,st_mode=stat.S_IFDIR|0o755,st_nlink=1,st_size=0)
        regular=dict(st_uid=0,st_gid=0,st_mode=stat.S_IFREG|0o644,st_nlink=1,st_size=5)
        cases=(('owner',helper,dict(st_uid=1000)),
               ('group-write',helper,dict(st_mode=stat.S_IFREG|0o664)),
               ('world-write',helper,dict(st_mode=stat.S_IFREG|0o646)),
               ('symlink',helper,dict(st_mode=stat.S_IFLNK|0o777)),
               ('ancestor-owner',helper.parent,dict(st_uid=1000)),
               ('ancestor-write',helper.parent,dict(st_mode=stat.S_IFDIR|0o775)))
        for name,target,change in cases:
            with self.subTest(name=name):
                def metadata(path):
                    values=dict(regular if path==helper else directory)
                    if path==target:values.update(change)
                    return SimpleNamespace(**values)
                with patch.object(Path,'lstat',metadata),patch.object(provision,'bounded') as read:
                    with self.assertRaises(PermissionError):provision.file_state(helper)
                    read.assert_not_called()

class MaterializeTests(unittest.TestCase):
    def setUp(self):
        self.fixture=registry_fixture.CompositeRegistryTests();self.fixture.setUp();self.addCleanup(self.fixture.tearDown)
        f=self.fixture
        for name,value in dict(BASE_ROOT=f.base.parent,STAGING_ROOT=f.stage.parent,protected_directory=lambda p:p,
                bounded=lambda path,limit:path.read_bytes()).items():
            p=patch.object(provision,name,value);p.start();self.addCleanup(p.stop)
        self.original=provision.materialize
        def verify(target,policy):
            return verify_composite_package(f.base,target,f.recovery_file,policy,trust=lambda p:p)
        p=patch.object(provision,'verify_target',side_effect=verify);p.start();self.addCleanup(p.stop)
        self.target=f.base.parent/provision.release_name(f.p['commit'])
    def test_actual_source_copy_preserves_full_manifest_and_reuses_without_replacement(self):
        f=self.fixture;self.original(f.p)
        before={p.relative_to(self.target).as_posix():(p.stat().st_ino,p.read_bytes()) for p in self.target.rglob('*') if p.is_file()}
        self.original(f.p)
        after={p.relative_to(self.target).as_posix():(p.stat().st_ino,p.read_bytes()) for p in self.target.rglob('*') if p.is_file()}
        self.assertEqual(before,after)
        self.assertEqual({name:raw for name,(_,raw) in before.items()},
            {p.relative_to(f.c).as_posix():p.read_bytes() for p in f.c.rglob('*') if p.is_file()})
        self.assertTrue(all(p.stat().st_mode&0o777==0o644 for p in self.target.rglob('*') if p.is_file()))
    def test_tampered_source_cannot_be_published_and_staging_is_cleaned(self):
        f=self.fixture;(f.c/'recover_trading/other.py').write_bytes(b'corrupt')
        with self.assertRaises(ValueError):self.original(f.p)
        self.assertFalse(self.target.exists());self.assertEqual(list(f.base.parent.glob('.gold-provision-*')),[])
    def test_existing_corrupt_target_is_retained_and_rejected(self):
        f=self.fixture;self.original(f.p);path=self.target/'recover_trading/other.py';path.write_bytes(b'corrupt')
        with self.assertRaises(ValueError):self.original(f.p)
        self.assertEqual(path.read_bytes(),b'corrupt')


class V23DashboardUpgradeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.bridge=self.root/'bridge';self.bridge.mkdir()
        self.units=self.root/'units';self.units.mkdir()
        self.old={'commit':'1'*40};self.new={'commit':'2'*40}
        self.payload={source:b'V23_PACKAGE=None\n# signed source\n'
                      for source,_ in provision.V23_DASHBOARD_SOURCES.values()}
        self.unit=self.units/'recover-strategy-policy-bridge.service'
        self.unit.write_bytes(b'[Service]\n')
        for name,value in dict(BRIDGE_DIR=self.bridge,SYSTEMD=self.units,
                               BASE_ROOT=self.root/'releases',trusted=lambda p:p,
                               bounded=lambda p,limit:p.read_bytes(),
                               BRIDGE_UNIT_BASE_SHA=provision.package._sha(self.unit.read_bytes())).items():
            p=patch.object(provision,name,value);p.start();self.addCleanup(p.stop)
        for name,(source,_) in provision.V23_DASHBOARD_SOURCES.items():
            (self.bridge/name).write_bytes(provision.render_v23_dashboard_source(self.payload[source],self.old['commit']))
    def test_exact_previous_signed_dashboard_is_accepted(self):
        with patch.object(provision,'v23_previous_binding',return_value=(self.old,self.payload)) as previous:
            overlay=provision.v23_dashboard_files(self.payload,self.new)
        previous.assert_called_once_with(self.new)
        for name,(source,_) in provision.V23_DASHBOARD_SOURCES.items():
            self.assertEqual(overlay[self.bridge/name],provision.render_v23_dashboard_source(self.payload[source],self.new['commit']))
            self.assertEqual((self.bridge/name).read_bytes(),provision.render_v23_dashboard_source(self.payload[source],self.old['commit']))
    def test_unknown_bridge_bytes_are_rejected(self):
        (self.bridge/'policy_bridge.py').write_bytes(b'unsigned modification')
        with patch.object(provision,'v23_previous_binding',return_value=(self.old,self.payload)):
            with self.assertRaisesRegex(PermissionError,'dashboard bridge differs'):
                provision.v23_dashboard_files(self.payload,self.new)
    def test_missing_or_unverified_predecessor_is_rejected(self):
        with patch.object(provision,'v23_previous_binding',side_effect=PermissionError('previous binding unverified')):
            with self.assertRaisesRegex(PermissionError,'previous binding unverified'):
                provision.v23_dashboard_files(self.payload,self.new)
    def test_already_current_does_not_require_previous_binding(self):
        for name,(source,_) in provision.V23_DASHBOARD_SOURCES.items():
            (self.bridge/name).write_bytes(provision.render_v23_dashboard_source(self.payload[source],self.new['commit']))
        with patch.object(provision,'v23_previous_binding') as previous:
            provision.v23_dashboard_files(self.payload,self.new)
            previous.assert_not_called()

if __name__=='__main__':unittest.main()
