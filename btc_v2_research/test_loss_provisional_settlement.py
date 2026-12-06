"""Offline provisional accounting and runtime regression tests."""
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
from decimal import Decimal
from btc_v2_research.demo_recovery_journal import RecoveryJournal
from btc_v2_research.loss_recovery_intelligence import RecoveryState
from btc_v2_research.loss_provisional_settlement import ProvisionalCheckpoint,apply_episode
from btc_v2_research.loss_provisional_runtime import ProvisionalRuntime


class ProvisionalTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.j=RecoveryJournal(self.tmp.name,"11")
        self.addCleanup(lambda:self.j.close())
        self.cp=ProvisionalCheckpoint(self.j)
        self.watermark(100)
        self.cp.bootstrap(snapshot=self.snap(100),now=100,through_us=100_000_000,baseline_verified=True)

    def snap(self,t):
        return dict(binding=SimpleNamespace(btc_id="11"),positions=[],orders=[],
            captured_at=t,quote_at=t,identity=dict(account_identity_verified=True,
                parent_membership_verified=True,gold_main_isolation_verified=True))

    def watermark(self,t):
        self.j.save_state("broker_history",dict(complete=True,account_verified=True,
            through_us=t*1_000_000,collection_started_us=1))

    def episode(self,i,opened,closed,exit_price):
        entry_id,exit_id=2*i-1,2*i
        fields=dict(side="buy",size=45,stop="42660.1",target="45981.1")
        payload=dict(symbol="BTCUSD",action="entry",fields=fields,prepared_at=opened-1)
        intent,_=self.j.reserve("entry:"+str(i),payload)
        self.j.record_operation(intent,"entry")
        self.assertTrue(self.j.claim(intent))
        self.j.acknowledge(intent,dict(id=entry_id,product_id=84,product_symbol="BTCUSD",
            side="buy",reduce_only=False,client_order_id=intent))
        self.j.own(dict(id=exit_id,product_id=84,product_symbol="BTCUSD",side="sell",
                       reduce_only=True,client_order_id=None),"fixture")
        orders=[dict(id=oid,product_id=84,symbol="BTCUSD",side=side,reduce_only=reduce,
                     quantity=45,unfilled=0,state="closed")
                for oid,side,reduce in ((entry_id,"buy",False),(exit_id,"sell",True))]
        fills=[dict(id="f"+str(oid),order_id=oid,product_id=84,symbol="BTCUSD",side=side,
                     settlement="USD",quantity=45,price=str(price),commission_usd="1",
                     filled_at_us=t*1_000_000)
               for oid,side,price,t in ((entry_id,"buy","43692",opened),(exit_id,"sell",exit_price,closed))]
        self.j.record_broker_observations(orders,fills,dict(complete=True,account_verified=True,
            through_us=(closed+1)*1_000_000,collection_started_us=1))
        return intent,fills,orders

    def advance(self,t):
        self.watermark(t)
        return self.cp.advance_provisional(snapshot=self.snap(t),now=t)

    def test_loss_reduces_size_immediately_without_funding(self):
        self.episode(1,101,102,"42704")
        r=self.advance(103)
        self.assertEqual(r["risk_multiplier"],"0.75")
        self.assertEqual(r["pending_funding"],1)
        self.assertTrue(self.cp.ready(self.snap(103),1,103))
        record=self.cp._checkpoint()["pending"][0]
        self.assertEqual(Decimal(record["pnl_before_funding"]),Decimal("-46.46"))
        self.assertEqual(record["funding_status"],"pending")
        self.assertEqual(self.advance(104)["enrolled"],0)
        self.assertEqual(self.cp.recovery.recovery().loss_level,1)

    def test_provisional_wins_never_restore_risk(self):
        self.episode(1,101,102,"42704")
        self.advance(103)
        for i in (2,3):
            self.episode(i,100+3*i-2,100+3*i-1,"45000")
            self.advance(100+3*i)
        self.assertEqual(self.cp.recovery.recovery().loss_level,1)
        self.assertEqual(len(self.cp._checkpoint()["pending"]),3)

    def test_final_funding_loss_applied_once_and_restart(self):
        intent,fills,orders=self.episode(1,101,102,"42704")
        self.advance(103)
        record=self.cp._checkpoint()["pending"][0]
        ep=dict(id=intent,sequence=1,initial_risk_usd=record["initial_risk_usd"])
        args=dict(account_id="11",episode=ep,fills=fills)
        result=dict(status="verified",gross_pnl="-44.46",fees="2",funding="-1",
                    net_pnl="-47.46")
        with patch("btc_v2_research.loss_provisional_settlement.settle_episode",return_value=result):
            r=self.cp.finalize_prefix(finalized=[dict(settlement=args)])
            self.assertEqual(r["status"],"reconciled")
            self.assertEqual(r["risk_multiplier"],"0.75")
            self.assertEqual(self.cp.finalize_prefix(finalized=[dict(settlement=args)])["status"],"withheld")
        self.j.close();self.j=RecoveryJournal(self.tmp.name,"11");self.cp=ProvisionalCheckpoint(self.j)
        self.assertEqual(self.cp.recovery.recovery().last_sequence,1)
        self.assertEqual(self.cp.recovery.recovery().loss_level,1)
        self.assertEqual(self.cp._checkpoint()["pending"],[])
        self.assertIsNotNone(self.j.state("v32_provisional_final_receipt:1"))

    def test_late_fill_and_unknown_ownership_withheld(self):
        self.advance(103)
        self.episode(1,101,102,"42704")
        self.assertEqual(self.advance(104)["status"],"withheld")
        self.assertFalse(self.cp.ready(self.snap(103),0,104))

    def test_missing_exit_fill_withheld(self):
        self.episode(1,101,102,"42704")
        with self.j.db:self.j.db.execute("DELETE FROM broker_fills WHERE id='f2'")
        self.assertEqual(self.advance(103)["status"],"withheld")
        self.assertEqual(self.cp.recovery.recovery().last_sequence,0)

    def test_runtime_refresh_does_not_call_funding_source(self):
        self.episode(1,101,102,"42704")
        history=Mock();history.sync.side_effect=lambda:(self.watermark(103) or {"current":True})
        source=Mock(side_effect=AssertionError("must not block entry"))
        runtime=ProvisionalRuntime(self.j,broker_history=history,clock=lambda:103,finalized_source=source)
        result=runtime.refresh(self.snap(103))
        self.assertTrue(result["ready"])
        self.assertEqual(result["risk_multiplier"],"0.75")
        self.assertTrue(runtime.ready(self.snap(103),1,103))
        source.assert_not_called()

    def test_funding_credit_cannot_erase_loss_and_only_final_wins_restore(self):
        state=RecoveryState("11")
        rec=dict(sequence=1,pnl_before_funding="-40",initial_risk_usd="50")
        state,_=apply_episode(state,rec,dict(net_pnl="1",market_recovered=True))
        self.assertEqual(state.loss_level,1)
        for seq in (2,3):
            rec=dict(sequence=seq,pnl_before_funding="20",initial_risk_usd="50")
            state,_=apply_episode(state,rec,dict(net_pnl="19",market_recovered=True))
        self.assertEqual(state.loss_level,0)


if __name__=="__main__":
    unittest.main()
