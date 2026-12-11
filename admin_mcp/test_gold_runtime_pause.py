"""Existing Backend and real entry-gate CAS against synthetic runtime evidence."""
import hashlib
import json
import sqlite3
import unittest
from contextlib import closing,contextmanager
from types import SimpleNamespace
from unittest.mock import patch
import test_gold_runtime_observation as fixture_module
from gold_control_backend import Backend,RuntimeAdapter
from gold_control_client import Control

C=fixture_module.C;M=fixture_module.M;R='c'*64;F='d'*64
class RuntimePauseTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixture_module.RuntimeObservationTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        f=self.fixture;self.gate=f.gate
        (self.gate.root/'operation.lock').touch(mode=0o600)
        self.policy=self.gate.root/'entry.json';policy=json.loads(self.policy.read_text());policy['paused']=False
        self.policy.write_text(json.dumps(policy))
        self.raw=dict(symbol='XAUTUSD',environment='demo',journal_read_only=True,broker_requests='GET only',
            operation_authorized=False,execution_effect='none',demo_identity_verified=True,
            account_identity_sha256=hashlib.sha256(b'123').hexdigest(),broker_snapshot_unchanged=True,
            active_orders_complete=True,complete_fill_history=True,observed_at=f.now,
            unresolved_order_count=0,pending_management_count=0,outstanding_episodes=0,outstanding_episodes_after_read=0,
            recovery_replay_status='no_outstanding_episodes',position_state='flat',bracket_state='no_orders_observed',
            journal_reconciliation_verified=True,
            broker_evidence_digest='e'*64)
        self.release=dict(symbol='XAUTUSD',environment='demo',commit_sha=C,manifest_sha256=M,
            base_manifest_sha256='f'*64,integrity_verified=True,signature_verified=True,registered=True)
        self.fail_after_pause=False;self.authorized=True
        def probe():
            if self.fail_after_pause and self.gate.observe()['paused']:raise ConnectionError('synthetic observation interruption')
            return dict(self.raw)
        @contextmanager
        def no_stopped_context():
            raise PermissionError('live runtime is not a maintenance snapshot')
            yield
        self.adapter=RuntimeAdapter(C,M,account='123',owner=f.uid,maintenance=no_stopped_context,
            source=f.source,clock=lambda:f.now,runtime=f.observer,
            registry=SimpleNamespace(inspect=lambda *a:dict(self.release)),probe=probe)
        # This fixture isolates the gate/identity path. Real target inventory
        # verification is exercised by test_gold_release_backend.
        self.adapter.verify_target=lambda *a:True
        self.backend=Backend(self.adapter,f.root/'backend.sqlite',claim=lambda *a:self.authorized,clock=lambda:f.now)
        self.backend.initialize()
        self.client=Control(call=lambda method,**kw:self.backend.dispatch(dict(method=method,**kw),peer_uid=0),clock=lambda:f.now)
    def state(self):return self.client.observe('gold_entry_pause',C,M)
    def execute(self,state):return self.client.execute('gold_entry_pause',C,M,state['state_digest'],request_id=R,fingerprint=F)
    def test_pause_uses_real_gate_without_changing_runtime(self):
        before=self.gate.observe();state=self.state();self.assertEqual(state['status'],'observed')
        result=self.execute(state)
        self.assertEqual(result['execution_effect'],'entry_pause_verified')
        after=self.gate.observe();self.assertTrue(after['paused']);self.assertEqual(after['generation'],before['generation']+1)
        self.assertEqual(self.fixture.state['MainPID'],'42')
        self.assertIsNone(self.adapter.operation)
    def test_protected_owned_position_does_not_disable_management(self):
        self.raw.update(outstanding_episodes=1,outstanding_episodes_after_read=1,recovery_replay_status='owned_open',
                        position_state='long',bracket_state='matching_legs_observed')
        self.assertEqual(self.execute(self.state())['execution_effect'],'entry_pause_verified')
        self.assertEqual(self.raw['position_state'],'long');self.assertEqual(self.raw['bracket_state'],'matching_legs_observed')
    def test_missing_authority_never_changes_gate(self):
        state=self.state();self.authorized=False
        with self.assertRaises(PermissionError):self.execute(state)
        self.assertFalse(self.gate.observe()['paused'])
    def test_unsigned_release_cannot_plan(self):
        self.release['signature_verified']=False
        self.assertEqual(self.state()['status'],'backend_unavailable_or_unverified')
    def test_other_account_cannot_plan(self):
        self.raw['account_identity_sha256']=hashlib.sha256(b'456').hexdigest()
        self.assertEqual(self.state()['status'],'backend_unavailable_or_unverified')
    def test_unprotected_position_cannot_plan(self):
        self.raw.update(outstanding_episodes=1,outstanding_episodes_after_read=1,recovery_replay_status='owned_open',
                        position_state='long',bracket_state='no_orders_observed')
        self.assertEqual(self.state()['status'],'backend_unavailable_or_unverified')
    def test_inflight_entry_prevents_gate_mutation(self):
        with self.gate.entry_window() as allowed:
            self.assertTrue(allowed)
            with self.assertRaises(BlockingIOError):self.execute(self.state())
            self.assertFalse(self.gate.observe()['paused'])
    def test_unknown_postcondition_is_not_replayed(self):
        state=self.state();self.fail_after_pause=True
        with self.assertRaises(ConnectionError):self.execute(state)
        self.assertTrue(self.gate.observe()['paused'])
        with closing(sqlite3.connect(self.backend.ledger)) as db:
            self.assertIsNone(db.execute('SELECT result FROM gold_control_claims WHERE request_id=?',(R,)).fetchone()[0])
        self.fail_after_pause=False
        with self.assertRaises(sqlite3.IntegrityError):self.execute(self.state())
        self.assertEqual(self.gate.observe()['generation'],1)
    def test_resume_without_review_and_reporting_is_denied(self):
        self.assertEqual(self.client.observe('gold_resume',C,M)['status'],'backend_unavailable_or_unverified')
    def test_operation_lock_replacement_prevents_gate_change(self):
        original=self.adapter.probe;replaced=[False]
        def probe():
            raw=original()
            if self.adapter.operation is not None and not replaced[0]:
                lock=self.gate.root/'operation.lock';lock.unlink();lock.touch(mode=0o600);replaced[0]=True
            return raw
        state=self.state()
        with patch.object(self.adapter,'probe',side_effect=probe):
            with self.assertRaises(PermissionError):self.execute(state)
        self.assertFalse(self.gate.observe()['paused'])

if __name__=='__main__':unittest.main()
