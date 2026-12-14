import unittest
from dataclasses import replace
from research.gold_v23.contracts import Position, MarketUpdate
from research.gold_v23.trend_pullback import PullbackSetup, plan, manage

class TrendPullbackTests(unittest.TestCase):
    def setUp(self):
        self.s = PullbackSetup(1,100,2,105,95,1,25,99,98,98,99,98,100,96,110,"a")
        self.kw = dict(tick=.01,contract_units=.001,risk_budget_usd=10,max_contracts=10000,costs_per_unit=.3)
        self.p = plan(self.s,**self.kw)
        self.pos = Position(self.p,100,self.p.stop,self.p.target)
        self.m = MarketUpdate(106,106,2,3,106,confirmed_trailing_swing=103)
    def test_long_and_risk(self):
        self.assertIsNotNone(self.p)
        self.assertEqual(self.p.stop,95.2)
        self.assertEqual(self.p.target,110)
        self.assertLessEqual(self.p.risk_usd,10)
    def test_short_mirror(self):
        s = PullbackSetup(-1,100,2,95,105,-1,25,101,102,102,101,102,100,104,90,"b")
        p=plan(s,**self.kw)
        self.assertEqual(p.stop,104.8)
        self.assertEqual(p.target,90)
        pos=Position(p,100,p.stop,p.target)
        m=MarketUpdate(94,94,2,3,94,confirmed_trailing_swing=97)
        self.assertEqual(manage(pos,m,tick=.01).action,"update_stop")
    def test_repeated_setup_rejected(self):
        self.assertIsNone(plan(replace(self.s,failed_setup_id="a"),**self.kw))
    def test_wrong_trend_rejected(self):
        self.assertIsNone(plan(replace(self.s,mid_direction=-1),**self.kw))
    def test_no_confirmation(self):
        self.assertIsNone(plan(replace(self.s,last_close=98),**self.kw))
    def test_unrealistic_target(self):
        self.assertIsNone(plan(replace(self.s,structural_target=101),**self.kw))
    def test_cost_destroys_reward(self):
        self.assertIsNone(plan(self.s,**dict(self.kw,costs_per_unit=9)))
    def test_invalid_evidence(self):
        self.assertIsNone(plan(replace(self.s,atr=float("nan")),**self.kw))
    def test_structural_stop(self):
        d=manage(self.pos,self.m,tick=.01)
        self.assertEqual(d.action,"update_stop")
        self.assertEqual(d.stop,102.2)
    def test_cost_aware_stop(self):
        d=manage(self.pos,replace(self.m,confirmed_trailing_swing=None,costs_per_unit=.5),tick=.01)
        self.assertEqual(d.stop,100.5)
    def test_no_stop_loosening(self):
        self.assertEqual(manage(replace(self.pos,current_stop=104),self.m,tick=.01).action,"maintain")
    def test_exit_structure(self):
        self.assertEqual(manage(self.pos,replace(self.m,structure_invalidated=True),tick=.01).action,"close")
    def test_time_exit(self):
        m=MarketUpdate(100.1,100.1,2,8,100.2)
        self.assertEqual(manage(self.pos,m,tick=.01).reason,"pullback_time_exit_no_followthrough")
    def test_target_extension(self):
        pos=replace(self.pos,current_stop=103)
        m=MarketUpdate(108,108,2,4,108,next_structural_target=115,momentum_confirmed=True)
        d=manage(pos,m,tick=.01)
        self.assertEqual((d.action,d.target),("update_target",115))
        self.assertEqual(manage(replace(pos,extensions=2),m,tick=.01).action,"maintain")
    def test_unprotected_extension(self):
        m=MarketUpdate(108,108,2,4,108,next_structural_target=115,momentum_confirmed=True)
        self.assertNotEqual(manage(self.pos,m,tick=.01).action,"update_target")
    def test_bracket_crossed(self):
        self.assertEqual(manage(self.pos,replace(self.m,mark=111),tick=.01).reason,"existing_bracket_crossed_reconcile")
    def test_wrong_owner(self):
        pos=replace(self.pos,plan=replace(self.p,family="mark_swing_continuation"))
        self.assertEqual(manage(pos,self.m,tick=.01).reason,"strategy_ownership_mismatch")
    def test_uncompleted_bar(self):
        self.assertEqual(manage(self.pos,replace(self.m,completed_bars=0),tick=.01).action,"maintain")

if __name__=="__main__":
    unittest.main()
