"""Exact frozen inventories and the existing approval/selector/reporting contract."""
import copy
import importlib.util
import io
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from gold_release_registry import V22_REVIEW_POLICY as P,validate_policy,verify_amendment_package,sha,current_exposure_policy
from gold_release_switch import runtime_argv,render,release_name
from gold_reporting_session import reporting_origin
from gold_control_client import checks_for,binding,FLAT_HISTORY_SCOPE
from gold_amendment_transition import plan,verify_journal_classes
from gold_runtime_gate import digest

ROOT=Path(__file__).resolve().parents[1]


def committed_tree(commit,prefix):
    archive=subprocess.check_output(['git','-C',str(ROOT),'-c','core.autocrlf=false','archive',commit,prefix])
    with tarfile.open(fileobj=io.BytesIO(archive)) as source:
        return {m.name[len(prefix)+1:]:source.extractfile(m).read() for m in source if m.isfile()}


class V22ReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        before=committed_tree('bfb51cca0349ed4739e640957e09fbd35f5791a4','releases/gold-management-amendment/source')
        patch=committed_tree(P['base_composite_commit'],'releases/gold-live-flat-entry-review/source')
        before.update(patch)
        old=dict(schema_version=1,state='unsigned_offline_review_only',symbol='XAUTUSD',scope='demo_only',
            base_release='gold-v21-consolidated-bfb51cca0349ed4739e640957e09fbd35f5791a4',
            base_manifest_sha256='65cd0f23660513fd7361bc583ffeb637a62618bf1067c8be438e1e9e689af4da',
            candidate_source_commit=P['base_composite_commit'],changed_paths=sorted(patch),
            signature_verified=False,deployment_authorized=False,
            sha256={n:sha(v) for n,v in sorted(before.items())})
        raw=(json.dumps(old,sort_keys=True,indent=2)+'\n').encode()
        if sha(raw)!=P['base_manifest_sha256']:raise AssertionError('deployed f695 baseline reconstruction mismatch')
        before['flat-history-review-manifest.json']=raw
        cls.before=before
        spec=importlib.util.spec_from_file_location('v22_review_builder',ROOT/'releases/gold-v22/package_review.py')
        cls.builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(cls.builder)
        with tempfile.TemporaryDirectory() as directory:
            report=cls.builder.build_operational(ROOT,directory,commit=P['commit'])
            if report['manifest_sha256']!=P['manifest_sha256']:raise AssertionError('frozen candidate mismatch')
            with tarfile.open(Path(directory)/'gold-v22-runtime.tar') as archive:
                cls.after={m.name:archive.extractfile(m).read() for m in archive if m.isfile()}

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        root=Path(self.temp.name);self.base=root/'base';self.target=root/'target'
        for location,files in ((self.base,self.before),(self.target,self.after)):
            for name,raw in files.items():
                p=location/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)

    def verify(self):return verify_amendment_package(self.base,self.target,P,trust=lambda p:p)

    def test_exact_full_size_package_and_journal_compatibility(self):
        raw,old,new=self.verify();self.assertEqual((old,new),(166,172));self.assertEqual(sha(raw),P['manifest_sha256'])
        verify_journal_classes(self.before['recover_trading/gold_v2_episode.py'],self.after['recover_trading/gold_v2_episode.py'],policy=P)
        self.assertFalse(json.loads(raw)['deployment_authorized'])

    def test_protected_engine_files_are_byte_identical(self):
        for name in ('gold_v21_scoring','gold_v2_stops','gold_v2_targets','gold_v2_entry_adapter',
                     'gold_entry_intelligence','gold_v2_quote_management','gold_v2_episode'):
            path='recover_trading/'+name+'.py';self.assertEqual(self.before[path],self.after[path],path)

    def test_execution_and_management_decisions_are_unchanged(self):
        import ast
        for filename,classname,changed in (('gold_v2_controller.py','Controller',{'collect','collect_history'}),
                                          ('management_executor.py','ManagementExecutor',{'_verify'})):
            def methods(raw):
                tree=ast.parse(raw)
                cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name==classname)
                return {n.name:ast.dump(n,include_attributes=False) for n in cls.body
                        if isinstance(n,ast.FunctionDef) and n.name not in changed}
            path='recover_trading/'+filename
            self.assertEqual(methods(self.before[path]),methods(self.after[path]),filename)

    def test_tampered_candidate_and_prior_rejected(self):
        for location in (self.base,self.target):
            path=location/'recover_trading/gold_v2_stops.py';old=path.read_bytes();path.write_bytes(old+b'\n# tamper')
            with self.assertRaises(ValueError):self.verify()
            path.write_bytes(old)

    def test_extra_file_rejected(self):
        (self.target/'unreviewed.py').write_bytes(b'')
        with self.assertRaises(ValueError):self.verify()

    def test_changed_policy_and_production_scope_rejected(self):
        for field,value in [('environment','live'),('manifest_sha256','0'*64),('commit','0'*40),('patch_blobs',{})]:
            candidate=copy.deepcopy(P);candidate[field]=value
            with self.assertRaises((ValueError,PermissionError)):validate_policy(candidate,P['commit'],P['manifest_sha256'])

    def test_old_and_new_exact_runtime_arguments(self):
        new=runtime_argv(P['commit'],P['manifest_sha256']);old=runtime_argv(*FLAT_HISTORY_SCOPE)
        self.assertEqual(new[-2:],('--strategy-policy','/var/lib/recover-trading/gold-v2-mark-execution/strategy-policy.sqlite'))
        self.assertNotIn('--strategy-policy',old)
        self.assertNotIn('--strategy-policy',runtime_argv(P['commit'],'0'*64))
        self.assertIn(' '.join(new),render(Path('/releases'),release_name(P['commit']),P['commit'],P['manifest_sha256']).decode())

    def test_reporting_epoch_and_flat_history_policy_preserved(self):
        from gold_release_registry import FLAT_HISTORY_REVIEW_POLICY
        self.assertEqual(reporting_origin(P),reporting_origin(FLAT_HISTORY_REVIEW_POLICY))
        self.assertTrue(current_exposure_policy(P));self.assertFalse(current_exposure_policy(dict(P,environment='live')))
        for action in ('gold_resume','gold_postdeploy_verify'):
            self.assertEqual(checks_for(binding(action,P['commit'],P['manifest_sha256'])),checks_for(binding(action,*FLAT_HISTORY_SCOPE)))

    def test_deploy_and_rollback_use_existing_paused_transition(self):
        for direction in ('deploy','rollback'):
            old,new=(FLAT_HISTORY_SCOPE,(P['commit'],P['manifest_sha256']))
            if direction=='rollback':old,new=new,old
            gate=dict(version=1,symbol='XAUTUSD',environment='demo',commit_sha=old[0],manifest_sha256=old[1],generation=7,paused=True)
            state=dict(ActiveState='inactive',SubState='dead',MainPID='0',ControlPID='0',NeedDaemonReload='no',WorkingDirectory='/releases/'+release_name(old[0]))
            args=dict(root=Path('/releases'),prior_commit=FLAT_HISTORY_SCOPE[0],prior_manifest=FLAT_HISTORY_SCOPE[1],
                candidate_commit=P['commit'],candidate_manifest=P['manifest_sha256'],direction=direction,observed_unit=state,
                observed_selector=render(Path('/releases'),release_name(old[0]),*old),observed_gate=gate,expected_gate_digest=digest(gate))
            result=plan(**args);self.assertTrue(result['target_gate']['paused']);self.assertEqual(result['target_gate']['commit_sha'],new[0])
            self.assertFalse(result['deployment_authorized'])
            args['observed_gate']=dict(gate,paused=False)
            with self.assertRaises(PermissionError):plan(**args)


if __name__=='__main__':unittest.main()
