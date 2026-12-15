"""Owned native runtime sampling, never an exchange connection."""
import unittest
from dataclasses import replace
from types import SimpleNamespace
from contextlib import closing
from unittest.mock import patch
from research.gold_v23 import operational_management as om,demo_execution as de
from research.gold_v23.vwap_mean_reversion import Vwap
import test_demo_execution as bridge
from test_independent_strategy_matrix import scenarios,directed
from test_historical_backtest import bar,config

class ManagementTests(unittest.TestCase):
    setUp=bridge.BridgeTests.setUp
    journal=bridge.BridgeTests.journal
    flat=bridge.BridgeTests.flat
    propose=bridge.BridgeTests.propose
    send=bridge.BridgeTests.send
    owner=bridge.BridgeTests.owner
    owned=bridge.BridgeTests.owned
    fake=bridge.BridgeTests.fake
    def context(self,boundary):
        v=Vwap(max(0,boundary-3600),boundary,100,1,100)
        return SimpleNamespace(atr=1,mid_direction=1,hourly20=101,hourly50=100,macd=.5,prior_macd=.4,
            ema9=101,ema21=100,width=2,prior_width=1.5,contraction_streak=0,
            vwap=v,prior_vwap=replace(v,boundary=boundary-300),adx5=20,prior_rsi=40,rsi=45)
    def prepared(self,c=None,name="test"):
        c=c or self.c;j=self.journal(name);s,_,_=self.owned(j,c)
        now=c.features.boundary+900
        s=replace(s,at=now,mark=c.trail.mark,bid=c.trail.mark-.01,ask=c.trail.mark+.01)
        self.assertEqual(j.observe(s,now=now)["status"],"owned_open")
        bars=tuple(bar(t,100,101,99,100) for t in range(max(300,now-64*300),now,300))
        return j,s,bars,SimpleNamespace(context=lambda _:self.context(now))
    def test_all_six_both_directions_native_update_uses_current_mark(self):
        for original in scenarios():
            for side in (1,-1):
                c=directed(original,side)
                with self.subTest(family=c.module.FAMILY,side=side):
                    j,s,bars,adapter=self.prepared(c,c.module.FAMILY+str(side))
                    with patch.object(om,"vwap_at",return_value=self.context(s.at).vwap):
                        out=om.sample(j,s,bars,config(),now=s.at,adapter=adapter)
                    u=out["update"]
                    self.assertIsNotNone(u,out)
                    self.assertEqual(u.mark,s.mark);self.assertEqual(u.close,bars[-1].close)
                    self.assertIsNone(out["retention"])
                    # Call the real native manager, not a mock planner.
                    out2=j.manage(s,u,now=s.at,boundary=s.at)
                    self.assertNotEqual(out2["status"],"management_evidence_unavailable",out2)
                    self.assertTrue(any(x["code"]=="retention_cost_evidence_unavailable" for x in out["warnings"]))
                    self.assertEqual(self.owner(j)["plan"].family,c.module.FAMILY)
    def test_restart_repeated_bar_and_pause_preserve_owner_sampling(self):
        j,s,bars,a=self.prepared()
        self.modes[self.c.module.FAMILY]="disabled"
        out=om.sample(j,s,bars,config(),now=s.at,adapter=a,exit_fee_rate=.001,funding_paid=.02)
        self.assertIsNotNone(out["update"])
        self.assertIsNotNone(out["retention"])
        before=self.owner(j)["management_samples"]
        j=de.Journal(j.path,self.scope)
        out=om.sample(j,s,bars,config(),now=s.at,adapter=a,exit_fee_rate=.001,funding_paid=.02)
        self.assertEqual(self.owner(j)["management_samples"],before)
        self.assertEqual(out["retention"].last_at,s.at)
        self.assertEqual(self.owner(j)["retention_episode"].samples,1)
    def test_foreign_owner_rejected_without_sample(self):
        j,s,bars,a=self.prepared()
        out=om.sample(j,replace(s,entry_id="foreign"),bars,config(),now=s.at,adapter=a)
        self.assertIsNone(out["update"])
        self.assertNotIn("management_samples",self.owner(j))
    def test_tape_missing_and_gap_do_not_invent_vwap(self):
        c=next(c for c in scenarios() if c.module.FAMILY=="mark_vwap_mean_reversion")
        j,s,bars,a=self.prepared(c)
        ctx=self.context(s.at);ctx.vwap=None;ctx.prior_vwap=None
        out=om.sample(j,s,bars,config(),now=s.at,adapter=SimpleNamespace(context=lambda _:ctx))
        self.assertIsNone(out["update"]);self.assertIsNone(out["retention"])
        out=om.sample(j,s,bars[:-2]+bars[-1:],config(),now=s.at,adapter=SimpleNamespace(context=lambda _:ctx))
        self.assertIsNone(out["update"])
        self.assertIn("management_observation_gap",{w["code"] for w in out["warnings"]})
    def test_historical_gap_keeps_owned_management_available(self):
        j,s,bars,a=self.prepared()
        i=len(bars)//2
        self.assertGreater(len(bars),2)
        actual=bars[:i]+bars[i+1:]
        out=om.sample(j,s,actual,config(),now=s.at,adapter=a)
        self.assertIsNotNone(out["update"],out)
        self.assertIn("management_observation_gap",{w["code"] for w in out["warnings"]})
    def test_partial_quantity_restarts_retention_without_fake_full_exposure(self):
        j,s,bars,a=self.prepared();q=abs(s.signed_size)-1
        with closing(j.connect()) as db,db:
            state=j.state(db);state["owner"]["owned_qty"]=q;j.save(db,state)
        s=replace(s,signed_size=q,bracket_size=q)
        out=om.sample(j,s,bars,config(),now=s.at,adapter=a,exit_fee_rate=.001,funding_paid=0)
        self.assertEqual(out["retention"].plan.contracts,q)
        self.assertTrue(any(x["code"]=="retention_resampled_after_partial_exit" for x in out["warnings"]))

    def test_original_setup_is_durable_and_legacy_missing_is_explicit(self):
        j,s,bars,a=self.prepared()
        self.assertEqual(self.owner(j)["native_setup"],self.c.setup)
        j=de.Journal(j.path,self.scope)
        self.assertEqual(self.owner(j)["native_setup"],self.c.setup)
        with closing(j.connect()) as db,db:
            state=j.state(db);state["owner"].pop("native_setup");j.save(db,state)
        out=om.sample(j,s,bars,config(),now=s.at,adapter=a)
        self.assertIsNone(out["update"])
        self.assertEqual(out["warnings"][0]["code"],"original_setup_unavailable")
