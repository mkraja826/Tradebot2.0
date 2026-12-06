"""Offline runtime bridge tests; no actual broker reads or sends."""
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from btc_v2_research.demo_recovery_journal import RecoveryJournal
from btc_v2_research.loss_settlement_runtime import SettlementRuntime


class SettlementRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.j=RecoveryJournal(self.tmp.name,"11")
        self.addCleanup(self.j.close)
        self.now=100
        self.history=Mock()
        self.history.sync.side_effect=self.sync
        self.source=Mock(side_effect=self.finalized)
        self.runtime=SettlementRuntime(self.j,broker_history=self.history,
            finalized_source=self.source,clock=lambda:self.now)

    def snapshot(self,t):
        return dict(binding=SimpleNamespace(btc_id="11"),positions=[],orders=[],
            captured_at=t,quote_at=t,identity=dict(account_identity_verified=True,
                parent_membership_verified=True,gold_main_isolation_verified=True))

    def sync(self):
        self.j.save_state("broker_history",dict(complete=True,account_verified=True,
            through_us=int(self.now*1_000_000)))
        return dict(current=True)

    def finalized(self,**scope):
        return dict(**scope,complete_final_coverage=True,episodes=[])

    def boot(self):
        self.sync()
        self.runtime.checkpoint.bootstrap(snapshot=self.snapshot(100),now=100,
            through_us=100_000_000,baseline_verified=True)

    def test_never_automatically_bootstraps(self):
        r=self.runtime.refresh(self.snapshot(100))
        self.assertEqual(r["reason"],"explicit_baseline_required")
        self.assertFalse(self.runtime.ready(self.snapshot(100),0,100))
        self.source.assert_not_called()

    def test_fresh_snapshot_requires_coverage_after_capture(self):
        self.boot()
        self.now=105
        s=self.snapshot(104)
        r=self.runtime.refresh(s)
        self.assertTrue(r["ready"])
        self.source.assert_called_once_with(account_id="11",after_us=100_000_000,
            through_us=104_000_000,after_sequence=0)
        self.assertTrue(self.runtime.ready(s,0,105))
        self.assertFalse(self.runtime.ready(self.snapshot(105),0,105))

    def test_failed_refresh_invalidates_prior_readiness(self):
        self.boot()
        s=self.snapshot(100)
        self.assertTrue(self.runtime.refresh(s)["ready"])
        self.runtime.finalized_source=None
        self.assertEqual(self.runtime.refresh(s)["reason"],"finality_source_uncommissioned")
        self.assertFalse(self.runtime.ready(s,0,100))

    def test_source_scope_and_finality_cannot_be_assumed(self):
        self.boot()
        s=self.snapshot(100)
        self.source.side_effect=lambda **scope:dict(scope,complete_final_coverage=False,episodes=[])
        self.assertEqual(self.runtime.refresh(s)["reason"],"settlement_finality_or_scope_unverified")
        self.source.side_effect=lambda **scope:dict(scope,complete_final_coverage=True,episodes=[],extra=True)|{"account_id":"22"}
        self.assertEqual(self.runtime.refresh(s)["reason"],"settlement_finality_or_scope_unverified")

    def test_open_position_preserves_management(self):
        self.boot()
        s=self.snapshot(100);s["positions"]=[dict(size=-13)]
        self.assertEqual(self.runtime.refresh(s)["reason"],"position_or_orders_present")
        self.assertFalse(self.runtime.ready(s,0,100))
        self.source.assert_not_called()

    def test_slow_source_does_not_authorize_stale_snapshot(self):
        self.boot()
        s=self.snapshot(100)
        def slow(**scope):
            self.now=131
            return self.finalized(**scope)
        self.source.side_effect=slow
        self.assertEqual(self.runtime.refresh(s)["status"],"withheld")
        self.assertFalse(self.runtime.ready(s,0,131))


if __name__=="__main__":
    unittest.main()
