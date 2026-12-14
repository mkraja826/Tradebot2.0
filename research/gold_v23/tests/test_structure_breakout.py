import unittest
from dataclasses import replace
from research.gold_v23.contracts import Position
from research.gold_v23.structure_breakout import *

class BreakoutTests(unittest.TestCase):
    def setUp(self):
        self.b=Bar(99.8,101.1,99.7,101,300)
        self.x=BreakoutSetup(1,101,94,100,2,1.5,99.5,self.b,7)
        self.kw=dict(tick=.01,contract_units=.001,risk_budget_usd=10,max_contracts=10000,costs_per_unit=.3)
        self.p=plan(self.x,**self.kw)
        self.pos=Position(self.p,101,self.p.stop,self.p.target)
        self.m=BreakoutUpdate(103,103,2,3,103,2,0)
    def test_direct(self):
        self.assertEqual((self.p.family,self.p.stop,self.p.target),(FAMILY,99.3,106))
        self.assertLessEqual(self.p.risk_usd,10)
    def test_short(self):
        x=BreakoutSetup(-1,99,100,106,2,1.5,100.5,Bar(100.2,100.3,98.9,99,300),7)
        p=plan(x,**self.kw)
        self.assertEqual((p.stop,p.target),(100.7,94))
        d=manage(Position(p,99,p.stop,p.target),BreakoutUpdate(97,97,2,3,97,2,0),tick=.01)
        self.assertEqual(d.stop,98.7)
    def test_retest(self):
        x=replace(self.x,mode="retest",entry=100.5,retest=Bar(100,100.6,99.8,100.5,600))
        self.assertEqual(plan(x,**self.kw).stop,99.1)
    def test_retest_too_deep(self):
        x=replace(self.x,mode="retest",retest=Bar(99.5,101.2,99,101,600))
        self.assertIsNone(plan(x,**self.kw))
    def test_retest_order(self):
        self.assertIsNone(plan(replace(self.x,mode="retest",retest=self.b),**self.kw))
    def test_wick_only(self):
        self.assertIsNone(plan(replace(self.x,breakout=Bar(99.9,102,99.8,100.1,300)),**self.kw))
    def test_weak_body(self):
        self.assertIsNone(plan(replace(self.x,breakout=Bar(100.8,101.1,99.5,101,300)),**self.kw))
    def test_no_expansion(self):
        self.assertIsNone(plan(replace(self.x,prior_atr=2),**self.kw))
    def test_chasing(self):
        self.assertIsNone(plan(replace(self.x,entry=102),**self.kw))
    def test_prior_outside(self):
        self.assertIsNone(plan(replace(self.x,prior_close=101),**self.kw))
    def test_repeat(self):
        self.assertIsNone(plan(replace(self.x,failed_revision=7),**self.kw))
        self.assertIsNotNone(plan(replace(self.x,failed_revision=6),**self.kw))
    def test_volume_optional(self):
        self.assertIsNotNone(self.p)
        self.assertIsNone(plan(replace(self.x,relative_volume=.9),**self.kw))
        self.assertIsNotNone(plan(replace(self.x,relative_volume=1.5),**self.kw))
    def test_barrier_and_cost(self):
        self.assertIsNone(plan(replace(self.x,next_barrier=102),**self.kw))
        self.assertIsNone(plan(self.x,**dict(self.kw,costs_per_unit=3)))
    def test_bad_data(self):
        self.assertIsNone(plan(replace(self.x,atr=float("nan")),**self.kw))
        self.assertIsNone(plan(replace(self.x,side=True),**self.kw))
    def test_risk_cap(self):
        self.assertEqual(plan(self.x,**dict(self.kw,max_contracts=10)).contracts,10)
        self.assertIsNone(plan(self.x,**dict(self.kw,risk_budget_usd=.000001)))
    def test_acceptance_stop(self):
        m=replace(self.m,mark=102,close=102,best_close=102)
        self.assertEqual(manage(self.pos,m,tick=.01).stop,99.7)
    def test_cost_breakeven(self):
        self.assertEqual(manage(self.pos,replace(self.m,costs_per_unit=.305),tick=.01).stop,101.31)
    def test_consolidation_stop(self):
        m=replace(self.m,mark=104,close=104,best_close=104,consolidation_low=102.5,
                  consolidation_high=103.5,consolidation_break_confirmed=True)
        self.assertEqual(manage(self.pos,m,tick=.01).stop,102.1)
    def test_no_loosen(self):
        self.assertEqual(manage(replace(self.pos,current_stop=102),self.m,tick=.01).action,"maintain")
    def test_failed_range(self):
        m=BreakoutUpdate(99.5,99.5,2,2,101,0,1)
        self.assertEqual(manage(self.pos,m,tick=.01).reason,"failed_breakout_range_reentry")
        m=replace(m,mark=99.9,close=99.9,inside_streak=2)
        self.assertEqual(manage(self.pos,m,tick=.01).reason,"failed_breakout_range_reentry")
    def test_rejection_exit(self):
        m=replace(self.m,mark=101.5,close=101.5,rejection_confirmed=True)
        self.assertEqual(manage(self.pos,m,tick=.01).reason,"breakout_rejection_giveback")
    def test_time_exit(self):
        m=BreakoutUpdate(101.1,101.1,2,5,101.2,1,0)
        self.assertEqual(manage(self.pos,m,tick=.01).reason,"breakout_time_exit_no_acceptance")
    def test_extend(self):
        pos=replace(self.pos,current_stop=103.5)
        m=BreakoutUpdate(105.5,105.5,2,5,105.5,4,0,False,102.5,105,True)
        self.assertEqual(manage(pos,m,tick=.01).target,107.5)
        self.assertEqual(manage(replace(pos,extensions=2),m,tick=.01).action,"maintain")
        self.assertNotEqual(manage(self.pos,m,tick=.01).action,"update_target")
        self.assertEqual(manage(pos,replace(m,consolidation_break_confirmed=False),tick=.01).action,"maintain")
    def test_contract(self):
        pos=replace(self.pos,current_stop=102)
        m=replace(self.m,rejection_confirmed=True,nearer_barrier=104)
        self.assertEqual(manage(pos,m,tick=.01).target,104)
        self.assertEqual(manage(pos,replace(m,nearer_barrier=102.5),tick=.01).action,"maintain")
    def test_wrong_owner(self):
        self.assertEqual(manage(replace(self.pos,plan=replace(self.p,family="other")),self.m,tick=.01).reason,"strategy_ownership_mismatch")
    def test_crossed(self):
        self.assertEqual(manage(self.pos,replace(self.m,mark=107),tick=.01).reason,"existing_bracket_crossed_reconcile")
    def test_bad_history(self):
        for m in (replace(self.m,bars=0),replace(self.m,accepted_bars=4),replace(self.m,best_close=102),
                  replace(self.m,inside_streak=1),replace(self.m,costs_per_unit=-1)):
            self.assertIn(manage(self.pos,m,tick=.01).reason,("invalid_or_incomplete_evidence","inconsistent_range_acceptance"))
