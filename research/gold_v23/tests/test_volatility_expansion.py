import unittest
from dataclasses import replace
from research.gold_v23.contracts import Position
from research.gold_v23.volatility_expansion import (
    FAMILY, VERSION, ExpansionSetup, ExpansionUpdate, plan, manage
)

class ExpansionTests(unittest.TestCase):
    def setUp(self):
        self.kw=dict(tick=.01,contract_units=.001,risk_budget_usd=10,max_contracts=10000,costs_per_unit=.1)
        self.x=ExpansionSetup(1,100.4,97,100,1.8,2.5,1,1.5,20,4,99,97.7,100.5,97.6,100.4,.8,.05,7)
        self.p=plan(self.x,**self.kw)
        self.pos=Position(self.p,100.4,self.p.stop,self.p.target)
        self.m=ExpansionUpdate(104,104,2.1,2,1.7,.7,.05,3,104,104.5,0,0)
    def test_plan(self):
        self.assertEqual((self.p.family,self.p.version,self.p.stop,self.p.target),(FAMILY,VERSION,96.37,106))
        self.assertLessEqual(self.p.risk_usd,10)
    def test_short(self):
        x=ExpansionSetup(-1,99.6,100,103,1.8,2.5,1,1.5,20,4,101,102.3,102.4,99.5,99.6,-.8,.05,7)
        p=plan(x,**self.kw)
        self.assertEqual((p.stop,p.target),(103.63,94))
        pos=Position(p,99.6,p.stop,p.target)
        m=ExpansionUpdate(96,96,2.1,2,1.7,-.7,.05,3,96,95.5,0,0)
        self.assertEqual(manage(pos,m,tick=.01).stop,98.44)
    def test_no_compression(self):
        self.assertIsNone(plan(replace(self.x,compression_percentile=60),**self.kw))
    def test_squeeze_duration(self):
        self.assertIsNone(plan(replace(self.x,squeeze_bars=2),**self.kw))
    def test_band_expansion(self):
        self.assertIsNone(plan(replace(self.x,band_width=1.1),**self.kw))
    def test_atr_expansion(self):
        self.assertIsNone(plan(replace(self.x,prior_atr=2.4),**self.kw))
    def test_direction(self):
        self.assertIsNone(plan(replace(self.x,directional_momentum=-.5),**self.kw))
    def test_wick_only(self):
        self.assertIsNone(plan(replace(self.x,close=100.1,high=103),**self.kw))
    def test_prior_outside(self):
        self.assertIsNone(plan(replace(self.x,prior_close=101),**self.kw))
    def test_chasing(self):
        self.assertIsNone(plan(replace(self.x,entry=103),**self.kw))
    def test_spread(self):
        self.assertIsNone(plan(replace(self.x,spread=.6),**self.kw))
    def test_cycle_revision(self):
        self.assertIsNone(plan(replace(self.x,failed_revision=7),**self.kw))
        self.assertIsNotNone(plan(replace(self.x,failed_revision=6),**self.kw))
    def test_fees(self):
        self.assertIsNone(plan(self.x,**dict(self.kw,costs_per_unit=3)))
    def test_near_barrier_not_inflated(self):
        self.assertIsNone(plan(replace(self.x,next_barrier=101),**self.kw))
    def test_invalid(self):
        self.assertIsNone(plan(replace(self.x,atr=float("nan")),**self.kw))
        self.assertIsNone(plan(replace(self.x,side=True),**self.kw))
    def test_risk(self):
        self.assertEqual(plan(self.x,**dict(self.kw,max_contracts=10)).contracts,10)
        self.assertIsNone(plan(self.x,**dict(self.kw,risk_budget_usd=.00001)))
    def test_trailing(self):
        self.assertEqual(manage(self.pos,self.m,tick=.01).stop,101.56)
    def test_tighter_contraction_trail(self):
        m=replace(self.m,band_width=1.2,prior_band_width=2,contraction_streak=1)
        self.assertEqual(manage(self.pos,m,tick=.01).stop,102.19)
    def test_breakeven(self):
        m=replace(self.m,mark=104.3,close=104.3,best_close=104.3,
                  favorable_extreme=104.4,atr=4,costs_per_unit=.105)
        self.assertEqual(manage(self.pos,m,tick=.01).stop,100.51)
    def test_no_loosen(self):
        self.assertEqual(manage(replace(self.pos,current_stop=103),self.m,tick=.01).action,"maintain")
    def test_range_failure(self):
        m=replace(self.m,mark=99,close=99)
        self.assertEqual(manage(self.pos,m,tick=.01).reason,"compression_range_reentry")
    def test_direction_failure(self):
        m=replace(self.m,mark=100.2,close=100.2,directional_momentum=-.5)
        self.assertEqual(manage(self.pos,m,tick=.01).reason,"expansion_direction_failed")
    def test_volatility_collapse(self):
        m=replace(self.m,mark=101,close=101,band_width=1.2,prior_band_width=2,contraction_streak=2)
        self.assertEqual(manage(self.pos,m,tick=.01).reason,"volatility_collapse_exit")
    def test_stall(self):
        m=replace(self.m,mark=100.7,close=100.7,best_close=100.8,
                  favorable_extreme=101,bars=4,bars_since_progress=3)
        self.assertEqual(manage(self.pos,m,tick=.01).reason,"expansion_time_exit_no_followthrough")
    def test_extend(self):
        pos=replace(self.pos,current_stop=103.5)
        m=replace(self.m,mark=105,close=105,best_close=105,favorable_extreme=105.2,
                  atr=3,band_width=2.5,prior_band_width=2,fresh_expansion=True,next_barrier=108)
        self.assertEqual(manage(pos,m,tick=.01).target,108)
        self.assertEqual(manage(replace(pos,extensions=2),m,tick=.01).action,"maintain")
        self.assertNotEqual(manage(self.pos,m,tick=.01).action,"update_target")
        self.assertEqual(manage(pos,replace(m,fresh_expansion=False),tick=.01).action,"maintain")
    def test_contract_target(self):
        pos=replace(self.pos,current_stop=103)
        m=replace(self.m,band_width=1.2,prior_band_width=2,contraction_streak=1,nearer_barrier=105)
        self.assertEqual(manage(pos,m,tick=.01).target,105)
        self.assertEqual(manage(pos,replace(m,nearer_barrier=103),tick=.01).action,"maintain")
    def test_owner(self):
        self.assertEqual(manage(replace(self.pos,plan=replace(self.p,family="other")),self.m,tick=.01).reason,"strategy_ownership_mismatch")
    def test_crossed(self):
        self.assertEqual(manage(self.pos,replace(self.m,mark=107),tick=.01).reason,"existing_bracket_crossed_reconcile")
    def test_bad_history(self):
        for m in (replace(self.m,bars=0),replace(self.m,contraction_streak=4),replace(self.m,best_close=103),
                  replace(self.m,contraction_streak=1),replace(self.m,costs_per_unit=-1)):
            self.assertEqual(manage(self.pos,m,tick=.01).reason,"invalid_or_incomplete_evidence")
