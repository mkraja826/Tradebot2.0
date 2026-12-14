"""V2.3 status compatibility; real gate locks, synthetic process/broker evidence."""
import json,unittest
from pathlib import Path
from unittest.mock import patch
import test_gold_runtime_resume as fixture
import gold_release_registry as registry
from gold_runtime_gate import canonical
from gold_release_switch import PYTHON

class ResumeCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.RuntimeResumeTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        adapter=self.f.adapter;self.adapter=adapter
        model=json.loads((Path(__file__).resolve().parents[1]/'research/gold_v23/release_config.example.json').read_bytes())['model']
        cfg=dict(version='gold-v23-operational.1',environment='delta_india_demo',symbol='XAUTUSD',account_id='123',product_id=777,model=model)
        required=('operational_entry.py','operational_runtime.py','demo_execution.py','strategy_control.py','live_tape.py')
        adapter.amendment_policy=dict(version=4,symbol='XAUTUSD',environment='demo',commit=fixture.C,manifest_sha256=fixture.M,
            base_release='gold-v21-consolidated-'+registry.V23_BASE_COMMIT,base_composite_commit=registry.V23_BASE_COMMIT,
            base_manifest_sha256=registry.V23_BASE_MANIFEST,public_key_sha256=None,operating_configuration=cfg,
            configuration_sha256=registry.sha(canonical(cfg)),patch_blobs={'research/gold_v23/'+n:'a'*40 for n in required})
        registry.validate_policy(adapter.amendment_policy,fixture.C,fixture.M)
        adapter.selected_runtime=lambda:adapter.runtime
        adapter.current_probe=lambda:dict(self.f.fixture.raw)
        self.f.fixture.raw.update(historical_replay_skipped=True,journal_reconciliation_verified=False,complete_fill_history=False)
        observed=self.f.fixture.fixture
        args=[PYTHON,'-m','research.gold_v23.operational_entry','--execute-demo','--entry-gate-commit',fixture.C,'--entry-gate-manifest',fixture.M]
        (observed.process/'cmdline').write_bytes(b'\0'.join(x.encode() for x in args)+b'\0')
        observed.state['ExecStart']='{ argv[]='+' '.join(args)+' ; }'
        observed.report['controller']['status']='protected_entry_paused';observed.write_report()
        p=patch.object(registry,'v23_scope',side_effect=lambda c,m:(c,m)==(fixture.C,fixture.M));p.start();self.addCleanup(p.stop)
    def test_existing_v23_paused_status_is_ready_with_all_existing_proofs(self):
        state=self.f.state();self.assertEqual(state['status'],'observed')
        self.assertTrue(state['checks']['current_flat_verified']);self.assertTrue(state['checks']['independent_review'])
        result=self.f.execute(state)
        self.assertEqual(result['execution_effect'],'entry_resume_verified')
        self.assertFalse(self.f.gate.observe()['paused'])
        self.assertEqual(self.f.fixture.fixture.state['MainPID'],'42')
    def test_retry_and_unrecognized_statuses_remain_unverified(self):
        for status in ('broker_read_retry','observation_retry','unknown_status'):
            with self.subTest(status=status):
                self.f.fixture.fixture.report['controller']['status']=status;self.f.fixture.fixture.write_report()
                self.assertEqual(self.f.state()['status'],'backend_unavailable_or_unverified')
                self.assertTrue(self.f.gate.observe()['paused'])
    def test_status_does_not_replace_signed_independent_review(self):
        self.f.review['independent_review_verified']=False
        self.assertEqual(self.f.state()['status'],'backend_unavailable_or_unverified')
        self.assertTrue(self.f.gate.observe()['paused'])
    def test_current_position_or_pending_orders_still_prevent_flat_resume(self):
        for change in ({'outstanding_episodes':1,'outstanding_episodes_after_read':1}, {'unresolved_order_count':1}, {'pending_management_count':1}):
            original=dict(self.f.fixture.raw);self.f.fixture.raw.update(change)
            with self.subTest(change=change):self.assertEqual(self.f.state()['status'],'backend_unavailable_or_unverified')
            self.f.fixture.raw.clear();self.f.fixture.raw.update(original)
