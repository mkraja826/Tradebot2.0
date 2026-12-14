import unittest
from dataclasses import replace
from unittest.mock import patch
from itertools import permutations
from research.gold_v23 import macro_intelligence as m
from research.gold_v23 import arbitration as a, trend_pullback as tp, swing_continuation as sw
from research.gold_v23 import risk_allocation as ra, loss_recovery as lr
from research.gold_v23.market_features import Features, Economics

class MacroTests(unittest.TestCase):
    def setUp(self):
        self.now=7205
        self.f=Features(7200,self.now,100,99,2,99.9,100,prior_atr=2,
            ema9=99,ema21=98,hourly_ema20=105,hourly_ema50=95,mid_direction=1,
            adx5=30,adx15=30,macd=.5,prior_macd=.2)
        self.e=Economics(.01,.001,10,10000,.2,.1,0)
        self.t=tp.PullbackSetup(1,100,2,105,95,1,30,99,98,99,99,98,100,96,110,"fresh")
        self.s=sw.SwingSetup(1,100,2,99,98,30,.2,.5,99,100,98,95,99.5,97,108,7)
        self.cs=[a.Candidate(tp.FAMILY,7200,self.t),a.Candidate(sw.FAMILY,7200,self.s)]
        self.c=ra.DemoCapital("delta_india_demo","XAUTUSD",1000,1000,20,True,False)
        self.p=ra.RiskPolicy(.01,.2)
        self.ev=m.Event("cpi-1","cpi",7200,100,actual=3.2,consensus=3.1,
            released_at=7200,actual_available_at=7201,consensus_available_at=7000,surprise_scale=.1)
    def move(self,prior,current,*,end=7200,available=None):
        return m.Move(m.Point(prior,end-3600,end-3600),
                      m.Point(current,end,end if available is None else available),"research_fixture")
    def snap(self,**kw):
        return m.MacroSnapshot(self.now,**kw)
    def ctx(self,**kw):
        return m.evaluate(self.snap(**kw),as_of=self.now)
    def test_no_data_neutral(self):
        x=self.ctx()
        self.assertEqual((x.direction,x.coverage,x.confidence,x.event_risk),(0,0,0,0))
        self.assertFalse(x.calendar_known)
        self.assertEqual(m.adjustment(x,tp.FAMILY,1).score_delta,0)
    def test_empty_calendar_known(self):
        self.assertTrue(self.ctx(events=()).calendar_known)
    def test_dxy_inverse(self):
        self.assertAlmostEqual(self.ctx(dxy=self.move(100,100.25)).direction,-.4)
        self.assertAlmostEqual(self.ctx(dxy=self.move(100,99.75)).direction,.4)
    def test_yield_basis_points(self):
        x=self.ctx(us2y=self.move(4.25,4.30),us10y=self.move(4.25,4.20))
        self.assertAlmostEqual(x.direction,.10)
        self.assertAlmostEqual(x.coverage,.4)
    def test_no_reweight_missing(self):
        x=self.ctx(us10y=self.move(4,3.95))
        self.assertAlmostEqual(x.direction,.25)
        self.assertAlmostEqual(x.confidence,.25)
    def test_conflicting_signals(self):
        x=self.ctx(dxy=self.move(100,99.75),us2y=self.move(4,4.05),us10y=self.move(4,4.05))
        self.assertAlmostEqual(x.direction,0)
        self.assertAlmostEqual(x.coverage,.8)
        self.assertAlmostEqual(x.confidence,0)
    def test_clipping(self):
        x=self.ctx(dxy=self.move(100,110),us2y=self.move(4,9),us10y=self.move(4,10),events=(self.ev,))
        self.assertTrue(-1<=x.direction<=1)
        self.assertLess(x.direction,-.99)
    def test_stale_and_future_moves(self):
        x=self.ctx(dxy=self.move(100,99,end=5000),us2y=self.move(4,3.9,available=7206),
                   us10y=self.move(4,3.9,end=7500))
        self.assertEqual(x.direction,0)
        self.assertIn("dxy:stale",x.diagnostics)
        self.assertIn("us2y:invalid_or_future",x.diagnostics)
    def test_bad_horizon_and_values(self):
        move=self.move(100,101)
        x=self.ctx(dxy=replace(move,prior=replace(move.prior,observed_at=7000,available_at=7000)),
                   us2y=self.move(4,float("nan")))
        self.assertIn("dxy:wrong_horizon",x.diagnostics)
        self.assertEqual(x.direction,0)
        self.assertEqual(self.ctx(dxy=self.move(0,1)).direction,0)
    def test_mismatched_snapshot(self):
        x=m.evaluate(replace(self.snap(dxy=self.move(100,99)),as_of=7204),as_of=self.now)
        self.assertEqual(x.direction,0)
        self.assertEqual(x.event_risk,0)
    def test_cpi_surprise(self):
        x=self.ctx(events=(self.ev,))
        self.assertLess(x.direction,-.19)
        self.assertGreater(x.event_risk,.99)
        self.assertAlmostEqual(x.coverage,.2)
    def test_unemployment_sign(self):
        x=self.ctx(events=(replace(self.ev,kind="unemployment"),))
        self.assertGreater(x.direction,.19)
    def test_upcoming_event_no_direction(self):
        ev=m.Event("fed","fomc_statement",self.now+600,100)
        x=self.ctx(events=(ev,))
        self.assertEqual(x.direction,0)
        self.assertGreater(x.event_risk,0)
    def test_future_actual_not_used(self):
        x=self.ctx(events=(replace(self.ev,actual_available_at=self.now+1),))
        self.assertEqual(x.direction,0)
        self.assertGreater(x.event_risk,0)
    def test_revised_consensus_not_used(self):
        self.assertEqual(self.ctx(events=(replace(self.ev,consensus_available_at=7201),)).direction,0)
    def test_unknown_schedule_not_used(self):
        ev=m.Event("fed","fed_speech",self.now+600,self.now+1)
        x=self.ctx(events=(ev,))
        self.assertEqual((x.event_risk,x.direction),(0,0))
    def test_old_event_decay(self):
        ev=replace(self.ev,scheduled_at=4000,released_at=4000,actual_available_at=4001,consensus_available_at=3900)
        x=self.ctx(events=(ev,))
        self.assertLess(abs(x.direction),.03)
        self.assertEqual(x.event_risk,0)
        old=replace(ev,scheduled_at=3500,released_at=3500,actual_available_at=3501,consensus_available_at=3400)
        self.assertEqual(self.ctx(events=(old,)).direction,0)
    def test_event_duplicates(self):
        self.assertEqual(self.ctx(events=(self.ev,self.ev)),self.ctx(events=(self.ev,)))
        x=self.ctx(events=(self.ev,replace(self.ev,actual=3.0)))
        self.assertEqual(x.direction,0)
        self.assertEqual(x.event_risk,0)
    def test_simultaneous_events_average(self):
        ev=replace(self.ev,event_id="jobs",kind="unemployment")
        x=self.ctx(events=(self.ev,ev))
        self.assertAlmostEqual(x.direction,0)
        self.assertEqual(x,self.ctx(events=(ev,self.ev)))
    def test_six_strategy_suitability(self):
        self.assertEqual(set(m.SUITABILITY),set(a.FAMILIES))
        x=self.ctx(dxy=self.move(100,99),us2y=self.move(4,3.9),us10y=self.move(4,3.9))
        for family in a.FAMILIES:
            self.assertGreater(m.adjustment(x,family,1).score_delta,0)
            self.assertLess(m.adjustment(x,family,-1).score_delta,0)
            self.assertLessEqual(abs(m.adjustment(x,family,1).score_delta),1000)
        self.assertNotEqual(m.adjustment(x,tp.FAMILY,1).score_delta,m.adjustment(x,sw.FAMILY,1).score_delta)
    def test_event_penalty_is_bounded(self):
        x=self.ctx(events=(m.Event("fed","fomc_statement",self.now,100),))
        for family in a.FAMILIES:
            for side in (-1,1):
                v=m.adjustment(x,family,side)
                self.assertGreaterEqual(v.score_delta,-1000)
                self.assertLess(v.score_delta,0)
        self.assertGreater(m.adjustment(x,tp.FAMILY,1).score_delta,m.adjustment(x,"mark_vwap_mean_reversion",1).score_delta)
    def test_baseline_and_missing_equivalence(self):
        base=a.arbitrate(self.f,self.e,self.cs)
        self.assertIsNone(base.macro_context)
        for macro in (self.snap(),object(),replace(self.snap(),as_of=0)):
            r=a.arbitrate(self.f,self.e,self.cs,macro=macro)
            self.assertEqual(r.status,base.status)
            self.assertEqual([(x.family,x.score,x.plan) for x in r.ranked],
                             [(x.family,x.score,x.plan) for x in base.ranked])
    def test_adverse_macro_no_gate(self):
        macro=self.snap(dxy=self.move(100,101),us2y=self.move(4,4.1),us10y=self.move(4,4.1),events=(self.ev,))
        base=a.arbitrate(self.f,self.e,self.cs)
        r=a.arbitrate(self.f,self.e,self.cs,macro=macro)
        self.assertEqual(r.status,"selected")
        self.assertEqual(r.diagnostics,base.diagnostics)
        for x in r.ranked:
            old=next(p for p in base.ranked if p.family==x.family)
            self.assertEqual(x.plan,old.plan)
            self.assertLess(x.score,old.score)
            self.assertEqual(x.base_score,old.score)
        with patch.object(a,"score",return_value=(0,50)):
            r=a.arbitrate(self.f,self.e,self.cs,macro=macro)
            self.assertEqual(r.selected.score,0)
    def test_ranking_and_modes(self):
        macro=self.snap(dxy=self.move(100,99))
        with patch.object(a,"score",return_value=(5000,50)),patch.object(a,"economics",return_value=(2,.9)):
            r=a.arbitrate(self.f,self.e,self.cs,macro=macro)
            self.assertEqual(r.selected.family,sw.FAMILY)
            self.assertEqual(r,a.arbitrate(self.f,self.e,list(reversed(self.cs)),macro=macro))
            sh=a.arbitrate(self.f,self.e,self.cs,macro=macro,modes={sw.FAMILY:"shadow"})
            self.assertEqual(sh.selected.family,tp.FAMILY)
            dis=a.arbitrate(self.f,self.e,self.cs,macro=macro,modes={sw.FAMILY:"disabled"})
            self.assertEqual(len(dis.ranked),1)
    def test_risk_and_recovery_integration(self):
        macro=self.snap(dxy=self.move(100,101))
        base=ra.allocate(self.f,self.e,self.cs[:1],self.c,self.p)
        x=ra.allocate(self.f,self.e,self.cs[:1],self.c,self.p,macro=macro)
        self.assertEqual(x.status,"allocated")
        self.assertLessEqual(x.allocation.plan.contracts,base.allocation.plan.contracts)
        self.assertEqual(x.arbitration.macro_context,m.evaluate(macro,as_of=self.now))
        y=lr.recover(self.f,self.e,self.cs[:1],self.c,self.p,lr.Memory(),macro=macro)
        self.assertEqual(y.allocation,x.allocation)
        self.assertEqual(y.baseline.arbitration.macro_context,x.arbitration.macro_context)
    def test_macro_does_not_create_entry(self):
        macro=self.snap(dxy=self.move(100,99))
        r=a.arbitrate(self.f,self.e,[],macro=macro)
        self.assertEqual(r.status,"no_enabled_opportunity")
        self.assertIsNone(r.selected)

    def test_malformed_optional_component_isolated(self):
        x=self.ctx(dxy=self.move(100,10**1000),us10y=self.move(4,3.95),
                   events=(replace(self.ev,actual=10**1000),))
        self.assertAlmostEqual(x.direction,.25)
        self.assertIn("dxy:invalid_value",x.diagnostics)
        self.assertEqual(a.arbitrate(self.f,self.e,self.cs,
             macro=self.snap(dxy=self.move(100,10**1000))).status,"selected")
    def test_optional_evaluation_error_fallback(self):
        with patch.object(a,"evaluate",side_effect=[ValueError("bad optional feed"),m.evaluate(None,as_of=self.now)]):
            r=a.arbitrate(self.f,self.e,self.cs,macro=self.snap())
        base=a.arbitrate(self.f,self.e,self.cs)
        self.assertEqual(r.selected.plan,base.selected.plan)
        self.assertEqual(r.selected.score,base.selected.score)
