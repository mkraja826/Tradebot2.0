import unittest
from dataclasses import replace
from research.gold_v23.contracts import Position
from research.gold_v23.vwap_mean_reversion import *

class ReversionTests(unittest.TestCase):
    def setUp(self):
        self.pv=Vwap(0,300,110,5,100)
        self.v=Vwap(0,600,110,5,120)
        self.x=ReversionSetup(1,103, self.pv,self.v,2,2,18,29,36,100,103,102,
                              102,103.2,101.9,103,.05,7)
        self.kw=dict(tick=.01,contract_units=.001,risk_budget_usd=10,max_contracts=10000,costs_per_unit=.2)
        self.p=plan(self.x,**self.kw)
        self.pos=Position(self.p,103,self.p.stop,self.p.target)
        self.m=ReversionUpdate(107,107,Vwap(0,900,110,5,140),self.v,2,18,40,44,.05,3,107,0,0,105)
    def test_weighted_prints(self):
        v=from_trades([TradePrint(1,100,1),TradePrint(2,104,3)],anchor=0,boundary=3)
        self.assertAlmostEqual(v.value,103)
        self.assertAlmostEqual(v.sigma,3**.5)
        self.assertEqual(v.volume,4)
    def test_bad_prints(self):
        for prints in ([],[TradePrint(3,100,1)],[TradePrint(1,100,0)],
                       [TradePrint(2,100,1),TradePrint(1,100,1)]):
            self.assertIsNone(from_trades(prints,anchor=0,boundary=3))
    def test_long(self):
        self.assertEqual((self.p.family,self.p.version,self.p.stop,self.p.target),(FAMILY,VERSION,99.5,109.8))
        self.assertLessEqual(self.p.risk_usd,10)
    def test_short(self):
        x=ReversionSetup(-1,117,self.pv,self.v,2,2,18,71,64,117,120,118,
                          118,118.1,116.8,117,.05,7)
        p=plan(x,**self.kw)
        self.assertEqual((p.stop,p.target),(120.5,110.2))
        m=ReversionUpdate(113,113,Vwap(0,900,110,5,140),self.v,2,18,60,56,.05,3,113,0,0,115)
        self.assertEqual(manage(Position(p,117,p.stop,p.target),m,tick=.01).stop,115.8)
    def test_falling_knife(self):
        self.assertIsNone(plan(replace(self.x,low=99.9),**self.kw))
        self.assertIsNone(plan(replace(self.x,rsi=28),**self.kw))
    def test_reclaim(self):
        self.assertIsNone(plan(replace(self.x,close=102.4,entry=102.4,open=101.9),**self.kw))
    def test_no_prior_deviation(self):
        self.assertIsNone(plan(replace(self.x,prior_close=102.8),**self.kw))
    def test_strong_trend(self):
        self.assertIsNone(plan(replace(self.x,adx=30),**self.kw))
    def test_slope(self):
        self.assertIsNone(plan(replace(self.x,vwap=replace(self.v,value=111)),**self.kw))
    def test_expansion(self):
        self.assertIsNone(plan(replace(self.x,prior_atr=1),**self.kw))
    def test_spread(self):
        self.assertIsNone(plan(replace(self.x,spread=.5),**self.kw))
    def test_fees(self):
        self.assertIsNone(plan(self.x,**dict(self.kw,costs_per_unit=3)))
    def test_chase(self):
        self.assertIsNone(plan(replace(self.x,entry=105),**self.kw))
    def test_repeat(self):
        self.assertIsNone(plan(replace(self.x,failed_revision=7),**self.kw))
        self.assertIsNotNone(plan(replace(self.x,failed_revision=6),**self.kw))
    def test_invalid_vwap(self):
        for v in (replace(self.v,volume=0),replace(self.v,volume=99),
                  replace(self.v,anchor=1),replace(self.v,sigma=0)):
            self.assertIsNone(plan(replace(self.x,vwap=v),**self.kw))
    def test_invalid_input(self):
        self.assertIsNone(plan(replace(self.x,atr=float("nan")),**self.kw))
        self.assertIsNone(plan(replace(self.x,side=True),**self.kw))
    def test_risk(self):
        self.assertEqual(plan(self.x,**dict(self.kw,max_contracts=10)).contracts,10)
        self.assertIsNone(plan(self.x,**dict(self.kw,risk_budget_usd=.00001)))
    def test_swing_trailing(self):
        self.assertEqual(manage(self.pos,self.m,tick=.01).stop,104.2)
    def test_tightens_near_equilibrium(self):
        m=replace(self.m,mark=108,close=108,best_close=108)
        self.assertEqual(manage(self.pos,m,tick=.01).stop,104.6)
    def test_breakeven(self):
        m=replace(self.m,mark=108,close=108,best_close=108,recovery_swing=None,costs_per_unit=.205)
        self.assertEqual(manage(self.pos,m,tick=.01).stop,103.21)
    def test_monotone(self):
        self.assertEqual(manage(replace(self.pos,current_stop=105),self.m,tick=.01).action,"maintain")
    def test_target_contract(self):
        m=replace(self.m,vwap=replace(self.m.vwap,value=109))
        self.assertEqual(manage(self.pos,m,tick=.01).target,108.8)
    def test_target_never_chases(self):
        m=replace(self.m,vwap=replace(self.m.vwap,value=112),recovery_swing=None)
        self.assertEqual(manage(self.pos,m,tick=.01).action,"maintain")
    def test_extreme_failure(self):
        m=replace(self.m,mark=99.8,close=99.8)
        self.assertEqual(manage(self.pos,m,tick=.01).reason,"reversal_extreme_failed")
    def test_adverse_trend(self):
        m=replace(self.m,mark=102,close=102,vwap=replace(self.m.vwap,value=109.5),
                  adx=30,prior_rsi=40,rsi=35,adverse_streak=2)
        self.assertEqual(manage(self.pos,m,tick=.01).reason,"adverse_trend_acceleration")
    def test_giveback(self):
        m=replace(self.m,mark=104,close=104,prior_rsi=45,rsi=39,adverse_streak=2)
        self.assertEqual(manage(self.pos,m,tick=.01).reason,"reversion_profit_giveback")
    def test_equilibrium_exit(self):
        m=replace(self.m,vwap=replace(self.m.vwap,value=107))
        self.assertEqual(manage(self.pos,m,tick=.01).reason,"equilibrium_reached")
    def test_eroded_reward(self):
        m=replace(self.m,mark=102.9,close=102.9,best_close=103,
                  vwap=replace(self.m.vwap,value=103.3))
        self.assertEqual(manage(self.pos,m,tick=.01).reason,"equilibrium_reward_eroded")
    def test_time_exit(self):
        m=replace(self.m,mark=103.2,close=103.2,best_close=103.3,bars=6,bars_since_progress=4)
        self.assertEqual(manage(self.pos,m,tick=.01).reason,"reversion_time_exit")
        self.assertEqual(manage(self.pos,replace(self.m,bars=12),tick=.01).reason,"reversion_time_exit")
    def test_session_reset(self):
        m=replace(self.m,vwap=Vwap(800,900,110,5,10))
        self.assertEqual(manage(self.pos,m,tick=.01).reason,"vwap_session_reset")
    def test_crossed(self):
        self.assertEqual(manage(self.pos,replace(self.m,mark=111),tick=.01).reason,"existing_bracket_crossed_reconcile")
    def test_owner(self):
        self.assertEqual(manage(replace(self.pos,plan=replace(self.p,family="other")),self.m,tick=.01).reason,"strategy_ownership_mismatch")
    def test_bad_evidence(self):
        for m in (replace(self.m,bars=0),replace(self.m,best_close=106),
                  replace(self.m,costs_per_unit=-1),replace(self.m,adverse_streak=4)):
            self.assertEqual(manage(self.pos,m,tick=.01).reason,"invalid_or_incomplete_evidence")
