"""Synthetic cutover with real journals, checkpoint, selector and gate locks.

systemctl, exchange and signature providers are fixtures. No live services or
accounts are used; no production approval or deployment receipt is fabricated.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import unittest
from contextlib import closing
from types import SimpleNamespace
import test_gold_operational_checkpoint as journal_fixture
import test_gold_runtime_observation as process_fixture
from gold_control_backend import Backend,RuntimeAdapter
from gold_control_client import Control
from gold_runtime_gate import EntryGate
from gold_release_switch import BASELINE,SELECTOR,PYTHON,BASE_ARGS,release_name,render

C='a'*40;F='f'*64
def encoded(value):return json.dumps(value,sort_keys=True,separators=(',',':')).encode()
def sha(raw):return hashlib.sha256(raw).hexdigest()

class ReleaseBackendTests(unittest.TestCase):
    def setUp(self):
        self.journal=journal_fixture.OperationalCheckpointTests();self.journal.setUp();self.addCleanup(self.journal.doCleanups)
        self.process=process_fixture.RuntimeObservationTests();self.process.setUp();self.addCleanup(self.process.doCleanups)
        f=self.journal.fixture;g=self.process;self.now=g.now;self.starts=0;self.running=False;self.current=BASELINE
        with closing(sqlite3.connect(f.src/'episodes.sqlite')) as db:
            boundary=(self.now//300-2)*300
            db.execute('UPDATE gold_v2_episodes SET seed=?',(json.dumps(dict(account_id='123',client_id='entry',symbol='XAUTUSD',
                flat_verified=True,signal_boundary=boundary,flat_observed_at=boundary+1)),));db.commit()
        self.authorized=True;self.initialized=False;self.initializations=0;self.fail_initialization=False;self.recorded=False
        f.releases=g.releases;self.releases=g.releases;self.candidate=g.target
        base=self.releases/BASELINE;base.mkdir()
        source=b'class EpisodeJournal:\n    def __init__(self, path):\n        self.path=path\n'
        for root in (base,self.candidate):
            (root/'recover_trading').mkdir();(root/'recover_trading/gold_v2_episode.py').write_bytes(source)
        files={'recover_trading/gold_v2_episode.py':sha(source)}
        old=encoded({'sha256':files});(base/'management-window-manifest.json').write_bytes(old);self.base_manifest=sha(old)
        candidate=encoded({'sha256':files,'fixture_only':True});self.M=sha(candidate)
        (self.candidate/'composite-review-manifest.json').write_bytes(candidate)
        self.registry_report=dict(symbol='XAUTUSD',environment='demo',commit_sha=C,manifest_sha256=self.M,
            base_manifest_sha256=self.base_manifest,registered=True,integrity_verified=True,signature_verified=True)
        self.review=dict(independent_review_verified=True,review_sha256='d'*64,deployment_authorized=False,execution_effect='none')
        policy=json.loads((g.gate.root/'entry.json').read_text());policy['manifest_sha256']=self.M
        (g.gate.root/'entry.json').write_bytes(encoded(policy));(g.gate.root/'operation.lock').touch(mode=0o600)
        self.gate=EntryGate(C,self.M,root=g.gate.root,trust_root=lambda p:p,owner=g.uid)
        g.observer.gate=self.gate;g.observer.source=f.src;g.observer.locks=f.locks;g.observer.call=self.call
        (f.src/'mark_execution_status.json').write_bytes(g.path.read_bytes());(f.src/'mark_execution_status.json').chmod(0o600)
        info=f.lock.stat();(g.proc/'locks').write_text(f'1: FLOCK ADVISORY WRITE 42 {os.major(info.st_dev):02x}:{os.minor(info.st_dev):02x}:{info.st_ino} 0 EOF\n')
        self.args=[PYTHON,*BASE_ARGS,'--entry-gate-commit',C,'--entry-gate-manifest',self.M]
        (g.process/'cmdline').write_bytes(b'\0'.join(x.encode() for x in self.args)+b'\0')
        f.call=self.call;f.selector.write_bytes(render(self.releases,BASELINE,C,self.M))
        f.probe=lambda:dict(f.raw,observed_at=self.now)
        self.adapter=RuntimeAdapter(C,self.M,account='123',owner=g.uid,maintenance=f.boundary,source=f.src,
            destination=f.dest,clock=lambda:self.now,runtime=g.observer,registry=SimpleNamespace(inspect=lambda *a:dict(self.registry_report)),
            probe=f.probe,review=SimpleNamespace(inspect=lambda base:dict(self.review)),
            reporting=SimpleNamespace(inspect=self.inspect_reporting,initialize=self.initialize_reporting),
            ledger=f.root/'release-control.sqlite',unit_dir=f.unit,release_trust=lambda p:p,release_directory=lambda p:p,startup_seconds=1)
        self.backend=Backend(self.adapter,self.adapter.ledger,claim=lambda *a:self.authorized,clock=lambda:self.now);self.backend.initialize()
        self.client=Control(call=lambda method,**kw:self.backend.dispatch(dict(method=method,**kw),peer_uid=0),clock=lambda:self.now)
        self.checkpoint=self.execute('gold_checkpoint','b'*64)
    def call(self,*args):
        f=self.journal.fixture
        if args[0]=='daemon-reload':
            self.current=release_name(C) if b'--entry-gate-commit' in f.selector.read_bytes() else BASELINE
            return ''
        if args[0]=='start':
            # The old maintenance owner lock MUST have been handed off before
            # starting. An accidentally retained outer guard fails this test.
            with f.lock.open('rb') as lock:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.starts+=1;self.running=True
            f.raw.update(outstanding_episodes=0,outstanding_episodes_after_read=0,
                recovery_replay_status='no_outstanding_episodes',journal_reconciliation_verified=True)
            if not self.recorded:
                with closing(sqlite3.connect(f.src/'episodes.sqlite')) as db:
                    result=dict(status='closed',symbol='XAUTUSD',execution_effect='none',size=0,fill_ids=['entry-fill','exit-fill'])
                    db.execute('INSERT INTO gold_v2_episode_observations VALUES (?,?,?)',('entry',self.now,json.dumps(result)));db.commit()
                self.recorded=True
            return ''
        argv=[PYTHON,*BASE_ARGS] if self.current==BASELINE else self.args
        return '\n'.join(['ActiveState='+('active' if self.running else 'inactive'),
            'SubState='+('running' if self.running else 'dead'),'MainPID='+('42' if self.running else '0'),
            'ControlPID=0','NeedDaemonReload=no','WorkingDirectory='+str(self.releases/self.current),
            'ExecStart={ argv[]='+' '.join(argv)+' ; }'])
    def inspect_reporting(self):
        if not self.initialized:raise FileNotFoundError('synthetic session absent')
        return dict(initialized=True,symbol='XAUTUSD',environment='demo',commit_sha=C,manifest_sha256=self.M,
            account_identity_sha256=sha(b'123'),trading_authorized=False,execution_effect='none',reporting_digest='e'*64)
    def initialize_reporting(self,**kw):
        self.process.observer.inspect_locked()  # actual exclusive kernel gate required
        self.assertTrue(self.gate._read()['paused']);self.initializations+=1
        self.assertEqual(kw['checkpoint_manifest_sha256'],self.checkpoint['checkpoint_manifest_sha256'])
        if self.fail_initialization:raise OSError('synthetic session publication failure')
        self.initialized=True
    def state(self,action):return self.client.observe(action,C,self.M)
    def execute(self,action,rid):
        state=self.state(action);self.assertEqual(state['status'],'observed',state)
        return self.client.execute(action,C,self.M,state['state_digest'],request_id=rid,fingerprint=F)
    def test_deploy_selects_starts_paused_reconciles_and_initializes(self):
        result=self.execute('gold_release_deploy','c'*64)
        self.assertEqual(result['execution_effect'],'release_switch_verified')
        self.assertEqual(self.current,release_name(C));self.assertEqual(self.starts,1)
        self.assertTrue(self.gate.observe()['paused']);self.assertTrue(self.initialized)
        self.assertEqual(self.initializations,1)
        self.assertEqual(self.state('gold_postdeploy_verify')['status'],'observed')
    def test_actual_reporting_provider_completes_pending_deployment_claim(self):
        from gold_reporting_session import ReportingSession
        session=ReportingSession(self.process.observer,self.adapter.probe,ledger=self.backend.ledger,
            trust=lambda p:p,clock=lambda:self.now)
        self.adapter.reporting=session
        result=self.execute('gold_release_deploy','c'*64)
        self.assertEqual(result['execution_effect'],'release_switch_verified')
        self.assertEqual(session.projection()['next_trade_number'],1)
        self.assertEqual(session.projection()['session_pnl'],'0')
        self.assertTrue(self.gate.observe()['paused']);self.assertEqual(self.starts,1)
        doc=json.loads(session.path.read_bytes())
        self.assertEqual(doc['request_id'],'c'*64);self.assertEqual(doc['fingerprint'],F)
        self.assertEqual(doc['checkpoint_manifest_sha256'],self.checkpoint['checkpoint_manifest_sha256'])
    def test_retry_new_intent_recovers_only_missing_reporting_without_restart(self):
        self.fail_initialization=True
        with self.assertRaises(OSError):self.execute('gold_release_deploy','c'*64)
        self.assertEqual(self.starts,1);self.assertTrue(self.gate.observe()['paused'])
        self.fail_initialization=False
        self.assertEqual(self.execute('gold_release_deploy','d'*64)['execution_effect'],'release_switch_verified')
        self.assertEqual(self.starts,1);self.assertTrue(self.initialized)
    def test_code_only_rollback_preserves_latest_journals_and_stays_stopped(self):
        self.execute('gold_release_deploy','c'*64)
        self.running=False  # separate authorized stop prerequisite, not an adapter effect
        files=self.journal.fixture.src;before={p.name:p.read_bytes() for p in files.glob('*.sqlite')}
        result=self.execute('gold_release_rollback','d'*64)
        self.assertEqual(result['execution_effect'],'rollback_verified');self.assertEqual(self.current,BASELINE)
        self.assertFalse(self.running);self.assertEqual(self.starts,1)
        self.assertEqual(before,{p.name:p.read_bytes() for p in files.glob('*.sqlite')})
    def test_unreviewed_deployment_never_selects_or_starts(self):
        self.review['independent_review_verified']=False
        self.assertEqual(self.state('gold_release_deploy')['status'],'backend_unavailable_or_unverified')
        self.assertEqual(self.current,BASELINE);self.assertEqual(self.starts,0)
    def test_unlisted_candidate_file_denies_deployment(self):
        (self.candidate/'unreviewed.py').write_text('pass\n')
        self.assertEqual(self.state('gold_release_deploy')['status'],'backend_unavailable_or_unverified')
        self.assertEqual(self.starts,0)
    def test_changed_journal_class_denies_code_only_compatibility(self):
        (self.candidate/'recover_trading/gold_v2_episode.py').write_text('class EpisodeJournal:\n    pass\n')
        self.assertEqual(self.state('gold_release_deploy')['status'],'backend_unavailable_or_unverified')
        self.assertEqual(self.starts,0)
    def test_active_runtime_cannot_be_rolled_back_or_stopped_by_preflight(self):
        self.execute('gold_release_deploy','c'*64)
        self.assertEqual(self.state('gold_release_rollback')['status'],'backend_unavailable_or_unverified')
        self.assertTrue(self.running);self.assertEqual(self.starts,1)
    def test_missing_host_authority_prevents_cutover(self):
        state=self.state('gold_release_deploy');self.authorized=False
        with self.assertRaises(PermissionError):self.client.execute('gold_release_deploy',C,self.M,state['state_digest'],request_id='c'*64,fingerprint=F)
        self.assertEqual(self.current,BASELINE);self.assertEqual(self.starts,0)
    def test_running_target_mutation_is_not_a_verified_release(self):
        self.execute('gold_release_deploy','c'*64)
        (self.candidate/'recover_trading/gold_v2_episode.py').write_text('changed=1\n')
        self.assertEqual(self.state('gold_postdeploy_verify')['status'],'backend_unavailable_or_unverified')

if __name__=='__main__':unittest.main()
