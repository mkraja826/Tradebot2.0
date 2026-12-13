"""Exact adaptive SL release pair; no broker, installed policy or signing key."""
import copy
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch
from gold_release_registry import (ADAPTIVE_SL_REVIEW_POLICY as P,ACTIVE_V22_REVIEW_POLICY as PRIOR,
    validate_policy,verify_amendment_package,sha,current_exposure_policy)
from gold_release_switch import runtime_argv,render,release_name
from gold_reporting_session import reporting_origin
from gold_control_client import checks_for,binding
from gold_amendment_transition import plan,verify_journal_classes
from gold_runtime_gate import digest

ROOT=Path(__file__).resolve().parents[1]


def frozen_tree(commit):
    prefix='releases/gold-v22/source/'
    raw=subprocess.check_output(['git','-C',str(ROOT),'-c','core.autocrlf=false','archive',commit,
        prefix.rstrip('/'),'research/gold_v22'])
    with tarfile.open(fileobj=io.BytesIO(raw)) as source:
        files={m.name:source.extractfile(m).read() for m in source if m.isfile()}
    payload={n[len(prefix):]:v for n,v in files.items() if n.startswith(prefix)}
    for name in ('strategy_registry.py','signal_hypotheses.py','shadow_pipeline.py'):
        path='research/gold_v22/'+name;payload[path]=files[path]
    return payload


class AdaptiveSLReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before=frozen_tree(PRIOR['commit'])
        manifest=dict(schema_version=1,state='unsigned_offline_review_only',symbol='XAUTUSD',scope='demo_only',
            base_release=PRIOR['base_release'],base_manifest_sha256=PRIOR['base_manifest_sha256'],
            candidate_source_commit=PRIOR['commit'],changed_paths=sorted(PRIOR['patch_blobs']),
            signature_verified=False,deployment_authorized=False,
            sha256={n:sha(v) for n,v in sorted(cls.before.items())})
        raw=json.dumps(manifest,sort_keys=True,separators=(',',':')).encode()
        if sha(raw)!=PRIOR['manifest_sha256']:raise AssertionError('active ed569 inventory reconstruction mismatch')
        cls.before['gold-v22-runtime-manifest.json']=raw
        spec=importlib.util.spec_from_file_location('adaptive_sl_builder',ROOT/'releases/gold-v22/package_review.py')
        builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)
        with tempfile.TemporaryDirectory() as directory:
            cls.report=builder.build_operational(ROOT,directory,commit=P["commit"])
            with tarfile.open(Path(directory)/'gold-v22-runtime.tar') as archive:
                cls.after={m.name:archive.extractfile(m).read() for m in archive if m.isfile()}

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        root=Path(self.temp.name);self.base=root/'base';self.target=root/'target'
        for location,files in ((self.base,self.before),(self.target,self.after)):
            for name,raw in files.items():
                path=location/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)

    def verify(self):return verify_amendment_package(self.base,self.target,P,trust=lambda p:p)

    def test_reproduces_reviewed_archive_and_exact_four_file_delta(self):
        self.assertEqual(self.report['archive_sha256'],'39b08a00c7abf1ca0b78dfdf79e120816facab47dd045a3af4d40a6c65f3e06b')
        raw,before,after=self.verify()
        self.assertEqual((before,after),(172,172));self.assertEqual(sha(raw),P['manifest_sha256'])
        self.assertEqual({n for n in self.after if n!='gold-v22-runtime-manifest.json' and self.before[n]!=self.after[n]},set(P['patch_blobs']))
        self.assertFalse(self.report['deployment_authorized'])
        verify_journal_classes(self.before['recover_trading/gold_v2_episode.py'],self.after['recover_trading/gold_v2_episode.py'],policy=P)

    def test_exact_active_rollback_identity_and_binding(self):
        self.assertEqual((P['base_composite_commit'],P['base_manifest_sha256']),(PRIOR['commit'],PRIOR['manifest_sha256']))
        doc=json.loads(subprocess.check_output(['git','show','bf1c3df0cef211f550592c1c070a76bd60ccdfec:admin_mcp/GOLD-REVIEW-BINDING.json'],cwd=ROOT))
        self.assertEqual(doc,dict(version=1,scope='gold_demo_review_binding',gold_policy=P))

    def test_tampered_candidate_or_rollback_files_are_rejected(self):
        for location in (self.base,self.target):
            path=location/'recover_trading/gold_v2_stops.py';raw=path.read_bytes();path.write_bytes(raw+b'\n# tamper')
            with self.assertRaises(ValueError):self.verify()
            path.write_bytes(raw)

    def test_unlisted_file_and_modified_profile_are_rejected(self):
        (self.target/'unreviewed.py').write_bytes(b'')
        with self.assertRaises(ValueError):self.verify()
        for field,value in (('environment','live'),('base_composite_commit','0'*40),('patch_blobs',{})):
            changed=copy.deepcopy(P);changed[field]=value
            with self.assertRaises((ValueError,PermissionError)):validate_policy(changed,P['commit'],P['manifest_sha256'])

    def test_existing_runtime_policy_reporting_and_checks_are_preserved(self):
        old=runtime_argv(PRIOR['commit'],PRIOR['manifest_sha256']);new=runtime_argv(P['commit'],P['manifest_sha256'])
        self.assertEqual(old[:8],new[:8]);self.assertEqual(old[-2:],new[-2:])
        self.assertEqual(new[-2:],('--strategy-policy','/var/lib/recover-trading/gold-v2-mark-execution/strategy-policy.sqlite'))
        self.assertNotIn('--strategy-policy',runtime_argv(P['commit'],'0'*64))
        self.assertEqual(reporting_origin(PRIOR),reporting_origin(P))
        self.assertTrue(current_exposure_policy(P));self.assertTrue(current_exposure_policy(PRIOR))
        for action in ('gold_resume','gold_postdeploy_verify'):
            self.assertEqual(checks_for(binding(action,PRIOR['commit'],PRIOR['manifest_sha256'])),checks_for(binding(action,P['commit'],P['manifest_sha256'])))

    def test_inherited_strategy_registry_uses_the_reviewed_prior_blob(self):
        import gold_operational_provision as provision
        raw=self.after['research/gold_v22/strategy_registry.py']
        with patch.object(provision,'bounded',return_value=raw):
            self.assertEqual(provision.strategy_registry_source(P),raw)
        with patch.object(provision,'bounded',return_value=raw+b'\n# tamper'):
            with self.assertRaises(PermissionError):provision.strategy_registry_source(P)

    def test_existing_paused_transition_supports_immediate_code_rollback(self):
        for direction in ('deploy','rollback'):
            old,new=((PRIOR['commit'],PRIOR['manifest_sha256']),(P['commit'],P['manifest_sha256']))
            if direction=='rollback':old,new=new,old
            gate=dict(version=1,symbol='XAUTUSD',environment='demo',commit_sha=old[0],manifest_sha256=old[1],generation=7,paused=True)
            state=dict(ActiveState='inactive',SubState='dead',MainPID='0',ControlPID='0',NeedDaemonReload='no',WorkingDirectory='/releases/'+release_name(old[0]))
            result=plan(root=Path('/releases'),prior_commit=PRIOR['commit'],prior_manifest=PRIOR['manifest_sha256'],
                candidate_commit=P['commit'],candidate_manifest=P['manifest_sha256'],direction=direction,observed_unit=state,
                observed_selector=render(Path('/releases'),release_name(old[0]),*old),observed_gate=gate,expected_gate_digest=digest(gate))
            self.assertEqual(result['target_gate']['commit_sha'],new[0]);self.assertTrue(result['target_gate']['paused'])
            self.assertFalse(result['deployment_authorized'])


if __name__=='__main__':unittest.main()
