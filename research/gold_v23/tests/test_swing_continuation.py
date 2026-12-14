import unittest
from dataclasses import replace
from research.gold_v23.contracts import Position
from research.gold_v23.swing_continuation import *

class SwingTests(unittest.TestCase):
    def setUp(self):
        self.s=SwingSetup(1,100,2,99,98,30,.2,.5,99,100,98,95,99.5,97,108,7)
        self.kw=dict(tick=.01,contract_units=.001,risk_budget_usd=10,max_contracts=10000,costs_per_unit=.3)
        self.p=plan(self.s,**self.kw)
        self.pos=Position(self.p,100,self.p.stop,self.p.target)
        self.m=SwingUpdate(105,105,2,3,105,106,104,102,.3,.5,0)
    def test_plan(self):
        self.assertEqual((self.p.family,self.p.version,self.p.stop,self.p.target),(FAMILY,VERSION,96.4,108))
        self.assertLessEqual(self.p.risk_usd,10)
    def test_short(self):
        s=SwingSetup(-1,100,2,101,102,30,-.2,-.5,101,100,102,105,100.5,103,92,7)
        p=plan(s,**self.kw)
        self.assertEqual((p.stop,p.target),(103.6,92))
        self.assertEqual(manage(Position(p,100,p.stop,p.target),SwingUpdate(95,95,2,3,95,94,96,98,-.3,-.5,0),tick=.01).stop,98)
    def test_repeat(self):
        self.assertIsNone(plan(replace(self.s,failed_revision=7),**self.kw))
        self.assertIsNotNone(plan(replace(self.s,failed_revision=6),**self.kw))
    def test_structure(self):
        self.assertIsNone(plan(replace(self.s,retracement=94),**self.kw))
        self.assertIsNone(plan(replace(self.s,old_impulse=100),**self.kw))
    def test_fresh_break(self):
        self.assertIsNone(plan(replace(self.s,prior_close=100),**self.kw))
    def test_fading_entry(self):
        self.assertIsNone(plan(replace(self.s,macd=.1),**self.kw))
    def test_chasing(self):
        self.assertIsNone(plan(replace(self.s,entry=104),**self.kw))
    def test_weak_trend(self):
        self.assertIsNone(plan(replace(self.s,adx=15),**self.kw))
    def test_cost(self):
        self.assertIsNone(plan(self.s,**dict(self.kw,costs_per_unit=3)))
    def test_risk(self):
        self.assertEqual(plan(self.s,**dict(self.kw,max_contracts=10)).contracts,10)
        self.assertIsNone(plan(self.s,**dict(self.kw,risk_budget_usd=.00001)))
    def test_invalid(self):
        self.assertIsNone(plan(replace(self.s,atr=float("nan")),**self.kw))
        self.assertIsNone(plan(replace(self.s,side=True),**self.kw))
    def test_trailing(self):
        self.assertEqual(manage(self.pos,self.m,tick=.01).stop,102)
    def test_tightening(self):
        self.assertEqual(manage(self.pos,replace(self.m,macd=.2),tick=.01).stop,103.2)
    def test_breakeven(self):
        m=replace(self.m,atr=4,favorable_extreme=105,costs_per_unit=.305)
        self.assertEqual(manage(self.pos,m,tick=.01).stop,100.31)
    def test_monotonic(self):
        self.assertEqual(manage(replace(self.pos,current_stop=103),self.m,tick=.01).action,"maintain")
    def test_crossed(self):
        self.assertEqual(manage(self.pos,replace(self.m,mark=109),tick=.01).reason,"existing_bracket_crossed_reconcile")
    def test_structure_exit(self):
        self.assertEqual(manage(self.pos,replace(self.m,invalidated=True),tick=.01).reason,"swing_structure_invalidated")
    def test_reversal(self):
        m=replace(self.m,close=99,mark=99,ema9=100,ema21=101,macd=-.1)
        self.assertEqual(manage(self.pos,m,tick=.01).reason,"confirmed_momentum_reversal")
    def test_giveback(self):
        m=replace(self.m,close=102,mark=102,ema9=103,ema21=101,macd=.1)
        self.assertEqual(manage(self.pos,m,tick=.01).reason,"momentum_exhaustion_giveback")
    def test_stall(self):
        m=SwingUpdate(100.2,100.2,2,6,100.4,100.5,100,99,.2,.3,5)
        self.assertEqual(manage(self.pos,m,tick=.01).reason,"swing_time_exit_no_followthrough")
    def test_extend(self):
        pos=replace(self.pos,current_stop=104)
        m=replace(self.m,mark=106,close=106,best_close=106,favorable_extreme=106,atr=3,new_impulse=True,next_target=112)
        self.assertEqual(manage(pos,m,tick=.01).target,112)
        self.assertEqual(manage(replace(pos,extensions=2),m,tick=.01).action,"maintain")
        self.assertEqual(manage(pos,replace(m,new_impulse=False),tick=.01).action,"maintain")
        self.assertNotEqual(manage(self.pos,m,tick=.01).action,"update_target")
    def test_contract_target(self):
        pos=replace(self.pos,current_stop=104)
        m=replace(self.m,macd=.2,nearer_target=106.5)
        self.assertEqual(manage(pos,m,tick=.01).target,106.5)
        self.assertEqual(manage(pos,replace(m,nearer_target=104.9),tick=.01).action,"maintain")
    def test_owner(self):
        for p in (replace(self.p,family="mark_trend_pullback"),replace(self.p,version="old")):
            self.assertEqual(manage(replace(self.pos,plan=p),self.m,tick=.01).reason,"strategy_ownership_mismatch")
    def test_bad_bars(self):
        for m in (replace(self.m,bars=0),replace(self.m,favorable_extreme=104),replace(self.m,bars_since_extreme=4),replace(self.m,costs_per_unit=-1)):
            self.assertEqual(manage(self.pos,m,tick=.01).reason,"invalid_or_incomplete_evidence")
