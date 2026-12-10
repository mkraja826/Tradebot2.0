"""Synthetic review/reporting dependencies with a real Linux gate lock.

No production approvals, signing keys, exchange accounts or service controls.
"""
import hashlib
import sqlite3
import unittest
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import patch
import test_gold_runtime_pause as fixture_module

C=fixture_module.C;M=fixture_module.M;R='e'*64;F='f'*64
class RuntimeResumeTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixture_module.RuntimePauseTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        f=self.fixture;self.adapter=f.adapter;self.client=f.client;self.gate=f.gate
        self.gate.pause(self.gate.observe()['state_digest'])
        self.review=dict(independent_review_verified=True,review_sha256='a'*64,deployment_authorized=False,execution_effect='none')
        self.session=dict(initialized=True,symbol='XAUTUSD',environment='demo',commit_sha=C,manifest_sha256=M,
            account_identity_sha256=hashlib.sha256(b'123').hexdigest(),trading_authorized=False,execution_effect='none',reporting_digest='b'*64)
        self.adapter.review=SimpleNamespace(inspect=lambda base:dict(self.review))
        self.adapter.reporting=SimpleNamespace(inspect=lambda:dict(self.session))
        module=f.fixture.target/'recover_trading';module.mkdir()
        self.calendar=module/'gold_v2_entry_hours.py'
        self.calendar.write_text('def entry_pause_reason(timestamp):\n    return None\n')
    def state(self):return self.client.observe('gold_resume',C,M)
    def execute(self,state):return self.client.execute('gold_resume',C,M,state['state_digest'],request_id=R,fingerprint=F)
    def test_resume_rechecks_under_actual_exclusive_gate(self):
        state=self.state();self.assertEqual(state['status'],'observed')
        self.assertTrue(state['checks']['reporting_session'])
        result=self.execute(state)
        self.assertEqual(result['execution_effect'],'entry_resume_verified')
        self.assertFalse(self.gate.observe()['paused']);self.assertEqual(self.gate.observe()['generation'],2)
        self.assertEqual(self.fixture.fixture.state['MainPID'],'42')
    def test_signed_review_is_required_separately_from_release(self):
        self.review['independent_review_verified']=False
        self.assertEqual(self.state()['status'],'backend_unavailable_or_unverified')
        self.assertTrue(self.gate.observe()['paused'])
    def test_reporting_must_be_initialized_for_exact_account(self):
        for change in ({'initialized':False},{'account_identity_sha256':'0'*64},{'trading_authorized':True}):
            with self.subTest(change=change):
                old=dict(self.session);self.session.update(change)
                self.assertEqual(self.state()['status'],'backend_unavailable_or_unverified')
                self.session=old
    def test_existing_calendar_is_not_overridden(self):
        self.calendar.write_text("def entry_pause_reason(timestamp):\n    return 'nyse_holiday'\n")
        self.assertEqual(self.state()['status'],'backend_unavailable_or_unverified')
        self.assertTrue(self.gate.observe()['paused'])
    def test_unresolved_local_episode_cannot_resume(self):
        self.fixture.raw.update(outstanding_episodes=1,outstanding_episodes_after_read=1,recovery_replay_status='closed')
        self.assertEqual(self.state()['status'],'backend_unavailable_or_unverified')
    def test_blocked_controller_report_cannot_resume(self):
        self.fixture.fixture.report['controller']['status']='unattributed_fill';self.fixture.fixture.write_report()
        self.assertEqual(self.state()['status'],'backend_unavailable_or_unverified')
    def test_reporting_change_invalidates_approval_binding(self):
        state=self.state();self.session['reporting_digest']='c'*64
        with self.assertRaises(PermissionError):self.execute(state)
        self.assertTrue(self.gate.observe()['paused'])
    def test_postcondition_failure_repauses_and_preserves_uncertainty(self):
        state=self.state();original=self.adapter.runtime.inspect
        def observe():
            if not self.gate.observe()['paused']:raise ConnectionError('synthetic runtime observation failure')
            return original()
        with patch.object(self.adapter.runtime,'inspect',side_effect=observe):
            with self.assertRaises(ConnectionError):self.execute(state)
        self.assertTrue(self.gate.observe()['paused'])
        with closing(sqlite3.connect(self.fixture.backend.ledger)) as db:
            self.assertIsNone(db.execute('SELECT result FROM gold_control_claims WHERE request_id=?',(R,)).fetchone()[0])
        with self.assertRaises(sqlite3.IntegrityError):self.execute(self.state())
        self.assertTrue(self.gate.observe()['paused'])

if __name__=='__main__':unittest.main()
