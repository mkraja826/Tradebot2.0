"""V3.2 policy integration on a deterministic simulated venue only."""
import json
from decimal import Decimal
import unittest
from unittest.mock import patch
from btc_v2_research import demo_activation as activation
from btc_v2_research import test_demo_engine as fixtures
from btc_v2_research.loss_execution_policy import LossExecutionPolicy


class ExecutionPolicyTests(unittest.TestCase):
    setUp=fixtures.EngineTests.setUp
    snapshot=fixtures.EngineTests.snapshot
    atomic_children=fixtures.EngineTests.atomic_children

    def policy(self, ready=lambda snapshot,sequence,now: True):
        policy=LossExecutionPolicy(self.journal,settlement_ready=ready)
        policy.shadow.state.initialize(verified_sequence=0,flat_verified=True,
                                       settlement_checkpoint_verified=True)
        policy.shadow.state.record_close(account_id="11",symbol="BTCUSD",sequence=1,
            net_pnl="-46.52",initial_risk_usd="50",reconciled=True,fully_closed=True,
            market_recovered=False)
        self.engine.loss_execution=policy
        return policy

    def entry(self,quantity,event="v32:entry:1"):
        return self.engine.execute(self.snapshot(),event=event,action="entry",side="buy",
                                   size=quantity,stop="59000",target="62000")

    def test_reduced_quantity_and_both_authorization_checks(self):
        policy=self.policy()
        provider=activation.AuthorizationProvider(revision="a"*40,account="11",
                     clock=lambda:self.now,loss_execution=policy)
        self.engine.authorize=provider
        snapshot=self.snapshot()
        self.assertEqual(snapshot["sizing"]["quantity"],66)
        self.assertEqual(policy.entry(snapshot=snapshot,recovery={"status":"flat"},
                          stop="59000",now=self.now)["proposed_quantity"],49)
        with patch.object(provider,"active",return_value=True):
            with self.assertRaises(ValueError):self.entry(66)
            with self.assertRaises(ValueError):self.entry(48)
            self.assertFalse(self.venue.calls)
            result=self.entry(49)
        self.assertEqual(result["status"],"confirmed")
        self.assertEqual(len(self.venue.calls),1)
        self.assertEqual(json.loads(self.venue.calls[0].data)["size"],49)
        self.assertEqual(snapshot["sizing"]["quantity"],66)
        self.assertFalse(self.journal.pending())

    def test_settlement_unavailable_cannot_fall_back_to_full_risk(self):
        policy=self.policy(ready=lambda *args:False)
        self.assertEqual(policy.entry(snapshot=self.snapshot(),recovery={"status":"flat"},
                     stop="59000",now=self.now)["reason"],"settlement_not_current")
        for q in (49,66):
            with self.assertRaises(ValueError):self.entry(q)
        self.assertFalse(self.venue.calls)

    def test_settlement_withdrawal_after_reservation_is_unsent(self):
        checks=[]
        def ready(*args):
            checks.append(1)
            return len(checks)==1
        self.policy(ready=ready)
        with self.assertRaises(ValueError):self.entry(49)
        self.assertFalse(self.venue.calls)
        self.assertFalse(self.journal.pending())
        intent,state=self.journal.db.execute("SELECT id,state FROM intents").fetchone()
        self.assertEqual(state,"rejected")
        self.assertEqual(self.journal.state("pre_send_abort:"+intent)["reason"],"preparation_failed")

    def test_v31_cannot_send_v32_intents(self):
        with self.assertRaises(ValueError):self.entry(66)
        self.policy()
        provider=activation.AuthorizationProvider(revision="a"*40,account="11",clock=lambda:self.now)
        self.engine.authorize=provider
        with patch.object(provider,"active",return_value=True):
            self.assertEqual(self.entry(49)["status"],"disabled")
        self.assertFalse(self.venue.calls)

    def test_owned_stop_amendment_and_reduce_only_exit_use_existing_executor(self):
        policy=self.policy()
        self.assertEqual(self.entry(49)["status"],"confirmed")
        self.atomic_children()
        self.venue.mark="59700"
        snapshot=self.snapshot()
        recovery=self.engine.reconcile(snapshot)
        self.assertEqual(recovery["status"],"protected")
        with self.assertRaises(ValueError):
            self.engine.execute(snapshot,event="v32:stop:0:amend",action="amend",
                                order_id=200,trigger="59500")
        close_time=self.now//300*300
        market=dict(context=dict(status="observed",asof=self.now,atr=200,hour_trend=-1,
                                 checks={"prior_low":59550}),
                    five=[dict(time=close_time-600,close=59500),
                          dict(time=close_time-300,close=59500)],
                    weighted={"features":{"flow":-0.9}})
        p=policy.stop(snapshot=snapshot,recovery=recovery,market=market,now=self.now)
        self.assertEqual(p["action"],"amend")
        result=self.engine.execute(snapshot,event="v32:stop:1:amend",action=p["action"],**p["fields"])
        self.assertEqual(result["status"],"confirmed")
        self.assertEqual(Decimal(self.venue.orders[200]["stop_price"]),Decimal("59500"))
        self.assertEqual(self.venue.orders[201]["stop_price"],"62000")
        with self.assertRaises(ValueError):
            self.engine.execute(self.snapshot(),event="v32:stop:2:amend",action="amend",
                                order_id=200,trigger="59000")
        with self.assertRaises(ValueError):
            self.engine.execute(self.snapshot(),event="v32:stop:3:amend",action="amend",
                                order_id=201,trigger="63000")
        self.now+=300
        market["context"]["asof"]=self.now
        market["five"].append(dict(time=close_time,close=59500))
        snapshot=self.snapshot()
        p=policy.stop(snapshot=snapshot,recovery=self.engine.reconcile(snapshot),
                      market=market,now=self.now)
        self.assertEqual(p["action"],"exit")
        result=self.engine.execute(snapshot,event="v32:stop:4:exit",action=p["action"],**p["fields"])
        self.assertEqual(result["status"],"confirmed")
        self.assertTrue(json.loads(self.venue.calls[-1].data)["reduce_only"])


class GrantScopeTests(unittest.TestCase):
    def test_v32_requires_separate_scope_and_acceptance_evidence(self):
        args=dict(revision="a"*40,account="11",now=1000)
        old=activation.review_request(**args,evidence={k:"b"*64 for k in activation.GATES})
        new=activation.review_request(**args,evidence={k:"b"*64 for k in activation.GATES_V32},v32=True)
        activation.validate_request(old,**args)
        activation.validate_request(new,**args,v32=True)
        with self.assertRaises(ValueError):activation.validate_request(old,**args,v32=True)
        with self.assertRaises(ValueError):activation.validate_request(new,**args)
        with self.assertRaises(ValueError):
            activation.review_request(**args,evidence={k:"b"*64 for k in activation.GATES},v32=True)


if __name__=="__main__":
    unittest.main()
