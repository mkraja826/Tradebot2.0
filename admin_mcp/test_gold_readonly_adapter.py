import tempfile,pathlib,unittest
from gold_control_client import Control,MUTATIONS
from gold_control_backend import Backend
from gold_readonly_adapter import ReadOnlyAdapter
C="a"*40;M="b"*64
class Tests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        self.raw=dict(symbol="XAUTUSD",environment="demo",demo_identity_verified=True,
                      journal_read_only=True,broker_requests="GET only",operation_authorized=False,
                      execution_effect="none",observed_at=100,broker_snapshot_unchanged=True,
                      active_orders_complete=True,complete_fill_history=True,
                      outstanding_episodes=1,outstanding_episodes_after_read=1,recovery_replay_status="closed",
                      position_state="flat",bracket_state="no_orders_observed",
                      unresolved_order_count=0,pending_management_count=0,
                      journal_consistency_verified=True,exclusive_controller_verified=True)
        self.adapter=ReadOnlyAdapter(C,M,lambda:dict(self.raw),clock=lambda:100)
        self.backend=Backend(self.adapter,pathlib.Path(self.t.name)/"fixture.sqlite",claim=lambda *a:True,clock=lambda:100)
        self.backend.initialize()
        self.client=Control(call=lambda method,**fields:self.backend.dispatch(dict(method=method,**fields),peer_uid=0),clock=lambda:100)
    def check(self,action="gold_reconcile"):return self.client.observe(action,C,M)
    def test_replay_not_journal_repair(self):
        r=self.check()
        self.assertTrue(r["checks"]["historical_attribution"])
        self.assertTrue(r["checks"]["complete_exchange_history"])
        self.assertFalse(r["checks"]["journal_consistency"])
        self.assertEqual(r["status"],"prerequisites_unverified")
        self.assertFalse(r["operation_authorized"])
    def test_no_mutation_can_plan(self):
        for action in MUTATIONS:
            with self.subTest(action=action):
                r=self.check(action)
                self.assertFalse(r["checks"]["exclusive_controller"])
                with self.assertRaises(PermissionError):self.client.plan(action,C,M,r["state_digest"])
    def test_stale_evidence(self):
        self.raw["observed_at"]=69
        self.assertFalse(any(self.check()["checks"].values()))
    def test_incomplete_history(self):
        self.raw["complete_fill_history"]=False
        self.assertFalse(self.check()["checks"]["historical_attribution"])
    def test_snapshot_changed(self):
        self.raw["broker_snapshot_unchanged"]=False
        self.assertFalse(self.check()["checks"]["historical_attribution"])
    def test_missing_episode(self):
        self.raw["outstanding_episodes"]=0
        self.assertFalse(self.check()["checks"]["historical_attribution"])
    def test_unattributed_fill(self):
        self.raw["recovery_replay_status"]="unattributed_fill"
        self.assertFalse(self.check()["checks"]["historical_attribution"])
    def test_wrong_release(self):
        self.assertEqual(self.client.observe("gold_reconcile","c"*40,M)["status"],"backend_unavailable_or_unverified")
    def test_wrong_environment(self):
        self.raw["environment"]="live"
        self.assertEqual(self.check()["status"],"backend_unavailable_or_unverified")
    def test_wrong_broker_method(self):
        self.raw["broker_requests"]="POST"
        self.assertEqual(self.check()["status"],"backend_unavailable_or_unverified")
    def test_probe_cannot_authorize(self):
        self.raw["operation_authorized"]=True
        self.assertEqual(self.check()["status"],"backend_unavailable_or_unverified")
    def test_no_effect(self):
        with self.assertRaises(PermissionError):self.adapter.apply({})
