"""Existing operational endpoint + real checkpoint, inventories and CAS locks.

Exchange, systemd and process observations are synthetic; no live authority.
"""
import json
import os
import time
import signal
import sqlite3
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import test_gold_amendment_stopped_preflight as fixtures
from gold_control_backend import Backend,RuntimeAdapter
from gold_control_client import Control,CHECKS
from gold_release_switch import render,release_name,SELECTOR,PYTHON,BASE_ARGS
from gold_runtime_gate import EntryGate,canonical,digest

P=fixtures.P;C=P['commit'];M=P['manifest_sha256']
OLD=P['base_composite_commit'];OM=P['base_manifest_sha256']

class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.StoppedPreflightTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        a=self.f.a
        self.a=RuntimeAdapter.__new__(RuntimeAdapter);self.a.__dict__.update(a.__dict__)
        a=self.a
        # Use the actual class methods, rather than the read-only fixture's
        # closures bound to its SimpleNamespace.
        for name in ('scope','selector_state','review_report','amendment_pair_preflight'):
            a.__dict__.pop(name,None)
        a.amendment_policy=P;a.operation=None;a.capture=None;a.operation_inode=None;a.guard=None
        a.clock=time.time;a.startup_seconds=1;a.owner=os.geteuid()
        self.current=OLD;self.running=False;self.starts=0;self.fail_start=False;self.fail_reload=False
        self.authorized=True;self.proof_good=True
        a.runtime.call=self.call
        cp=self.f.c.fixture;cp.call=self.call
        a.runtime.account=a.account;a.runtime.owner=a.owner;a.runtime.source=a.source
        a.runtime.proc=cp.root/'synthetic-proc';a.runtime.locks=cp.locks;a.runtime.clock=time.time
        a.runtime.inspect=self.inspect;a.runtime.inspect_locked=self.inspect
        a.runtime.operating_window=lambda:True
        a.probe=lambda:dict(cp.raw,observed_at=int(time.time()))
        (a.runtime.gate.root/'operation.lock').touch(mode=0o600)
        self.backend=Backend(a,a.ledger,claim=lambda *args:self.authorized)
        self.client=Control(call=lambda method,**kw:self.backend.dispatch(dict(method=method,**kw),peer_uid=0))
        self.original_session=a.reporting.inspect()

    def inspect(self):
        if not self.running:raise PermissionError('synthetic runtime stopped')
        policy=self.a.runtime.gate._read()
        return dict(process_id=42,process_start_ticks=100,runtime_identity_verified=True,
            controller_status='entry_scanning_paused',gate=dict(paused=policy['paused'],
                generation=policy['generation'],state_digest=digest(policy)))

    def call(self,*args):
        a=self.a
        if args[0]=='daemon-reload':
            if self.fail_reload:raise RuntimeError('synthetic interrupted reload')
            self.current=C if (a.unit_dir/SELECTOR).read_bytes()==render(a.runtime.releases,release_name(C),C,M) else OLD
            return ''
        if args[0]=='start':
            self.starts+=1
            if self.fail_start:raise RuntimeError('synthetic startup failure')
            self.running=True
            self.f.c.fixture.raw.update(outstanding_episodes=0,outstanding_episodes_after_read=0,
                recovery_replay_status='no_outstanding_episodes',journal_reconciliation_verified=True)
            return ''
        self.assertEqual(args[0],'show')
        manifest=M if self.current==C else OM
        argv=(PYTHON,*BASE_ARGS,'--entry-gate-commit',self.current,'--entry-gate-manifest',manifest)
        return '\n'.join(['ActiveState='+('active' if self.running else 'inactive'),
            'SubState='+('running' if self.running else 'dead'),'MainPID='+('42' if self.running else '0'),
            'ControlPID=0','NeedDaemonReload=no','WorkingDirectory='+str(a.runtime.releases/release_name(self.current)),
            'ExecStart={ argv[]='+' '.join(argv)+' ; }'])

    def observe(self,action):return self.client.observe(action,C,M)
    def execute(self,action,rid):
        state=self.observe(action);self.assertEqual(state['status'],'observed',state)
        return self.client.execute(action,C,M,state['state_digest'],request_id=rid,fingerprint='f'*64)
    def assert_epoch(self):self.assertEqual(self.a.reporting.inspect(),self.original_session)

    def test_complete_approved_deploy_and_stopped_code_rollback(self):
        journals={p.name:p.read_bytes() for p in self.a.source.glob('*.sqlite')}
        result=self.execute('gold_release_deploy','1'*64)
        self.assertEqual(result['execution_effect'],'release_switch_verified')
        self.assertEqual(self.current,C);self.assertEqual(self.starts,1)
        self.assertTrue(self.a.runtime.gate.observe()['paused']);self.assert_epoch()
        self.running=False
        result=self.execute('gold_release_rollback','2'*64)
        self.assertEqual(result['execution_effect'],'rollback_verified')
        self.assertEqual(self.current,OLD);self.assertFalse(self.running)
        oldgate=EntryGate(OLD,OM,root=self.a.runtime.gate.root,owner=os.geteuid(),trust_root=lambda p:p)
        self.assertTrue(oldgate.observe()['paused']);self.assert_epoch()
        self.assertEqual(journals,{p.name:p.read_bytes() for p in self.a.source.glob('*.sqlite')})

    def test_missing_authorization_never_switches(self):
        state=self.observe('gold_release_deploy');self.authorized=False
        with self.assertRaises(PermissionError):
            self.client.execute('gold_release_deploy',C,M,state['state_digest'],request_id='1'*64,fingerprint='f'*64)
        self.assertEqual(self.current,OLD);self.assertEqual(self.starts,0);self.assert_epoch()

    def test_failed_start_retains_paused_selected_candidate(self):
        self.fail_start=True
        with self.assertRaises(RuntimeError):self.execute('gold_release_deploy','1'*64)
        self.assertEqual(self.current,C);self.assertFalse(self.running)
        self.assertTrue(self.a.runtime.gate.observe()['paused']);self.assert_epoch()
        # Same claimed request cannot transmit another start.
        state=self.observe('gold_release_deploy')
        with self.assertRaises(Exception):
            self.client.execute('gold_release_deploy',C,M,state['state_digest'],request_id='1'*64,fingerprint='f'*64)
        self.assertEqual(self.starts,1)
        self.fail_start=False
        self.assertEqual(self.execute('gold_release_deploy','2'*64)['status'],'succeeded')
        self.assertEqual(self.starts,2);self.assert_epoch()

    def test_interrupted_pair_never_automatically_starts_or_replays(self):
        self.fail_reload=True
        with self.assertRaises(RuntimeError):self.execute('gold_release_deploy','1'*64)
        self.assertFalse(self.running);self.assertEqual(self.starts,0);self.assert_epoch()
        for action in ('gold_release_deploy','gold_release_rollback','gold_resume'):
            self.assertEqual(self.observe(action)['status'],'backend_unavailable_or_unverified')

    def test_stale_state_rejected_before_selection(self):
        state=self.observe('gold_release_deploy')
        self.f.session['reporting_digest']='c'*64
        with self.assertRaises(PermissionError):
            self.client.execute('gold_release_deploy',C,M,state['state_digest'],request_id='1'*64,fingerprint='f'*64)
        self.assertEqual(self.current,OLD);self.assertEqual(self.starts,0)

    def test_finishing_paused_candidate_never_restarts_or_resets_epoch(self):
        self.execute('gold_release_deploy','1'*64)
        self.execute('gold_release_deploy','2'*64)
        self.assertEqual(self.starts,1);self.assert_epoch()

    def test_unverified_review_rejected(self):
        self.a.review=None
        self.assertEqual(self.observe('gold_release_deploy')['status'],'backend_unavailable_or_unverified')
        self.assertEqual(self.starts,0)

    def test_real_process_kill_preserves_pending_claim_and_denies_replay(self):
        state=self.observe('gold_release_deploy');self.assertEqual(state['status'],'observed')
        child=os.fork()
        if child==0:
            def killed(*args):
                if args[0]=='daemon-reload':os.kill(os.getpid(),signal.SIGKILL)
                return self.call(*args)
            self.a.runtime.call=killed;self.f.c.fixture.call=killed
            try:self.client.execute('gold_release_deploy',C,M,state['state_digest'],request_id='3'*64,fingerprint='f'*64)
            finally:os._exit(8)
        _,status=os.waitpid(child,0)
        self.assertTrue(os.WIFSIGNALED(status));self.assertEqual(os.WTERMSIG(status),signal.SIGKILL)
        with sqlite3.connect(self.a.ledger) as db:
            self.assertIsNone(db.execute('SELECT result FROM gold_control_claims WHERE request_id=?',('3'*64,)).fetchone()[0])
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone(),('ok',))
        self.assertTrue(self.a.runtime.gate.observe()['paused']);self.assert_epoch()
        self.assertEqual(self.observe('gold_release_deploy')['status'],'backend_unavailable_or_unverified')
        with self.assertRaises(Exception):
            self.client.execute('gold_release_deploy',C,M,state['state_digest'],request_id='3'*64,fingerprint='f'*64)
        self.assertEqual(self.starts,0)

    def test_pause_prior_runtime_uses_prior_gate_without_restart(self):
        root=self.a.runtime.gate.root
        old=EntryGate(OLD,OM,root=root,owner=os.geteuid(),trust_root=lambda p:p)
        policy=old._read();policy['paused']=False;(root/'entry.json').write_bytes(canonical(policy))
        self.running=True
        def inspect():
            data=old._read()
            return dict(process_id=42,process_start_ticks=100,runtime_identity_verified=True,
                controller_status='market_data_unavailable',gate=dict(paused=data['paused'],
                    generation=data['generation'],state_digest=digest(data)))
        with patch('gold_control_backend.RuntimeObservation',return_value=SimpleNamespace(gate=old,inspect=inspect)):
            self.assertEqual(self.execute('gold_entry_pause','4'*64)['status'],'succeeded')
        self.assertTrue(old.observe()['paused']);self.assertTrue(self.running)
        self.assertEqual(self.starts,0);self.assert_epoch()

    def test_prior_runtime_cannot_resume_under_candidate_authority(self):
        self.running=True
        self.assertEqual(self.observe('gold_resume')['status'],'backend_unavailable_or_unverified')
        self.assertEqual(self.starts,0)
