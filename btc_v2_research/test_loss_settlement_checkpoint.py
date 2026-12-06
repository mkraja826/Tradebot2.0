"""Offline tests of the atomic settlement enrollment boundary."""
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from btc_v2_research.demo_recovery_journal import RecoveryJournal
from btc_v2_research.loss_settlement_checkpoint import SettlementCheckpoint


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.j=RecoveryJournal(self.tmp.name,"11")
        self.addCleanup(lambda:self.j.close())
        self.cp=SettlementCheckpoint(self.j)
        self.snapshot=self.snap(100)
        self.watermark(100)

    def snap(self,t):
        return dict(binding=SimpleNamespace(btc_id="11"),positions=[],orders=[],
                    captured_at=t,quote_at=t,identity=dict(account_identity_verified=True,
                        parent_membership_verified=True,gold_main_isolation_verified=True))

    def watermark(self,t):
        self.j.save_state("broker_history",dict(complete=True,account_verified=True,
                                               through_us=t*1_000_000))

    def boot(self):
        return self.cp.bootstrap(snapshot=self.snapshot,now=100,through_us=100_000_000,
                                 baseline_verified=True)

    def fill(self,fid="f1",stamp=110_000_000):
        row=dict(id=fid,order_id=1,filled_at_us=stamp,symbol="BTCUSD",product_id=84,
                 settlement="USD",quantity=1,price="60000",side="buy",commission_usd="0")
        self.j.record_broker_observations([], [row],
            dict(complete=True,account_verified=True,through_us=130_000_000))
        return row

    def test_explicit_baseline_and_freshness(self):
        self.assertFalse(self.cp.ready(self.snapshot,0,100))
        with self.assertRaises(ValueError):
            self.cp.bootstrap(snapshot=self.snapshot,now=100,through_us=100_000_000,
                              baseline_verified=False)
        self.boot()
        self.assertTrue(self.cp.ready(self.snapshot,0,100))
        self.assertFalse(self.cp.ready(self.snap(101),0,101))
        self.assertFalse(self.cp.ready(self.snapshot,0,131))
        with self.assertRaises(ValueError):self.boot()

    def test_empty_checkpoint_advance_and_new_fill_blocks(self):
        self.boot()
        self.watermark(120)
        result=self.cp.advance(snapshot=self.snap(120),now=120,through_us=120_000_000,
                              episodes=[],complete_final_coverage=True)
        self.assertEqual(result["status"],"advanced")
        self.assertTrue(self.cp.ready(self.snap(120),0,120))
        self.fill(stamp=125_000_000)
        self.assertFalse(self.cp.ready(self.snap(120),0,130))

    def test_unaccounted_fill_and_incomplete_evidence_withheld(self):
        self.boot()
        self.fill()
        for final in (False,True):
            result=self.cp.advance(snapshot=self.snap(130),now=130,through_us=130_000_000,
                                  episodes=[],complete_final_coverage=final)
            self.assertEqual(result["status"],"withheld")
        self.assertEqual(self.cp.recovery.recovery().last_sequence,0)

    def test_late_fill_invalidates_advanced_checkpoint(self):
        self.boot()
        self.watermark(120)
        self.cp.advance(snapshot=self.snap(120),now=120,through_us=120_000_000,
                        episodes=[],complete_final_coverage=True)
        self.fill(stamp=110_000_000)
        self.assertFalse(self.cp.ready(self.snap(120),0,130))
        result=self.cp.advance(snapshot=self.snap(130),now=130,through_us=130_000_000,
                              episodes=[],complete_final_coverage=True)
        self.assertEqual(result["status"],"withheld")

    def test_verified_enrollment_atomic_and_restart_safe(self):
        self.boot()
        fill=self.fill()
        self.j.own(dict(id=1,product_id=84,product_symbol="BTCUSD"),"fixture")
        self.j.own(dict(id=2,product_id=84,product_symbol="BTCUSD"),"fixture")
        ep=dict(id="ep1",sequence=1,start_us=105_000_000,end_us=120_000_000,
                entry_order_id=1,exit_order_ids=[2])
        args=dict(account_id="11",episode=ep,fills=[fill])
        item=dict(settlement=args,market_recovered=False)
        verified=dict(status="verified",account_id="11",symbol="BTCUSD",sequence=1,
                      net_pnl="-40",initial_risk_usd="50",reconciled=True,fully_closed=True)
        kwargs=dict(snapshot=self.snap(130),now=130,through_us=130_000_000,
                    episodes=[item],complete_final_coverage=True)
        with patch("btc_v2_research.loss_settlement_checkpoint.settle_episode",return_value=verified):
            result=self.cp.advance(**kwargs)
            self.assertEqual(result["status"],"advanced")
            self.assertEqual(result["risk_multiplier"],"0.75")
            self.assertEqual(self.cp.advance(**kwargs)["status"],"withheld")
        self.j.close()
        self.j=RecoveryJournal(self.tmp.name,"11")
        self.cp=SettlementCheckpoint(self.j)
        self.assertEqual(self.cp.recovery.recovery().last_sequence,1)
        self.assertIsNotNone(self.j.state("v32_settlement_receipt:1"))
        self.assertTrue(self.cp.ready(self.snap(130),1,130))


if __name__=="__main__":
    unittest.main()
