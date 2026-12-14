import unittest
from dataclasses import replace
from datetime import date,datetime,timezone
from research.gold_v23.contracts import Position
from research.gold_v23.opening_range_breakout import *

class OrbTests(unittest.TestCase):
    def setUp(self):
        self.w=session("london",date(2026,12,14))
        e=self.w.range_end
        self.r=opening_range(self.w,[Bar(e-600,98,100,96,99),Bar(e-300,99,99.7,97,98),
                                     Bar(e,98,99.8,97.5,99.5)],as_of=e)
        self.x=OrbSetup(1,101,self.r,Bar(e,98,99.8,97.5,99.5),
                        Bar(e+300,99.6,101.1,99.5,101),
                        Bar(e+600,100.9,101.4,100.6,101.1),
                        e+600,2,100,.8,.05,7)
        self.kw=dict(tick=.01,contract_units=.001,risk_budget_usd=10,max_contracts=10000,costs_per_unit=.2)
        self.p=plan(self.x,**self.kw)
        self.pos=Position(self.p,101,self.p.stop,self.p.target)
        t=self.p.signal_boundary+3*300
        self.m=OrbUpdate(t,t,103,103,2,101,.7,.05,3,103,0,0,102)
    def test_london_dst(self):
        for day,hour in [(date(2026,3,27),8),(date(2026,3,30),7),(date(2026,10,23),7),(date(2026,10,26),8)]:
            self.assertEqual(datetime.fromtimestamp(session("london",day).start,timezone.utc).hour,hour)
    def test_ny_dst(self):
        for day,hour in [(date(2026,3,6),13),(date(2026,3,9),12),(date(2026,10,30),12),(date(2026,11,2),13)]:
            d=datetime.fromtimestamp(session("new_york",day).start,timezone.utc)
            self.assertEqual((d.hour,d.minute),(hour,20))
    def test_asia_no_dst(self):
        for day in (date(2026,1,5),date(2026,7,6)):
            self.assertEqual(datetime.fromtimestamp(session("asia",day).start,timezone.utc).hour,0)
    def test_calendar(self):
        self.assertIsNone(session("asia",date(2026,12,13)))
        self.assertIsNone(session("asia",date(2026,12,14),holidays={date(2026,12,14)}))
        self.assertIsNone(session("asia",date(2026,12,14),minutes=20))
    def test_opening_range(self):
        self.assertEqual((self.r.low,self.r.high),(96,100))
    def test_range_30(self):
        w=session("new_york",date(2026,12,14),minutes=30)
        bars=[Bar(w.start+i*300,99,100,98,99) for i in range(1,7)]
        self.assertIsNotNone(opening_range(w,bars,as_of=w.range_end))
        for wrong in (bars[:-1],bars+[bars[-1]],bars[:2]+[bars[1]]+bars[3:],list(reversed(bars))):
            self.assertIsNone(opening_range(w,wrong,as_of=w.range_end))
        self.assertIsNone(opening_range(w,bars,as_of=w.range_end-1))
    def test_plan(self):
        self.assertEqual((self.p.family,self.p.version,self.p.stop,self.p.target),(FAMILY,VERSION,99.3,106))
        self.assertLessEqual(self.p.risk_usd,10)
    def test_short(self):
        e=self.w.range_end
        x=OrbSetup(-1,99,OpeningRange(self.w,100,104),Bar(e,102,102.5,100.2,100.5),
                   Bar(e+300,100.4,100.5,98.9,99),Bar(e+600,99.1,99.4,98.6,98.9),
                   e+600,2,100,-.8,.05,7)
        p=plan(x,**self.kw)
        self.assertEqual((p.stop,p.target),(100.7,94))
        t=p.signal_boundary+900
        m=OrbUpdate(t,t,97,97,2,99,-.7,.05,3,97,0,0,98)
        self.assertEqual(manage(Position(p,99,p.stop,p.target),m,tick=.01).stop,98.5)
    def test_no_early_or_late(self):
        self.assertIsNone(plan(replace(self.x,as_of=self.w.range_end-1),**self.kw))
        self.assertIsNone(plan(replace(self.x,as_of=self.w.entry_cutoff),**self.kw))
    def test_stale_entry(self):
        self.assertIsNone(plan(replace(self.x,as_of=self.x.as_of+300),**self.kw))
    def test_breakout_acceptance(self):
        c=replace(self.x.acceptance,close=99.9,low=99.8)
        self.assertIsNone(plan(replace(self.x,acceptance=c),**self.kw))
    def test_wick_only(self):
        b=replace(self.x.breakout,high=103,close=100.1)
        self.assertIsNone(plan(replace(self.x,breakout=b),**self.kw))
    def test_gap(self):
        self.assertIsNone(plan(replace(self.x,acceptance=replace(self.x.acceptance,end=self.x.as_of+300)),**self.kw))
    def test_momentum_and_vwap(self):
        self.assertIsNone(plan(replace(self.x,momentum=-1),**self.kw))
        self.assertIsNone(plan(replace(self.x,vwap=102),**self.kw))
    def test_spread_and_volume(self):
        self.assertIsNone(plan(replace(self.x,spread=.5),**self.kw))
        self.assertIsNone(plan(replace(self.x,relative_volume=.8),**self.kw))
        self.assertIsNotNone(plan(replace(self.x,relative_volume=1.5),**self.kw))
    def test_range_width(self):
        self.assertIsNone(plan(replace(self.x,range=replace(self.r,low=99)),**self.kw))
    def test_chasing(self):
        self.assertIsNone(plan(replace(self.x,entry=103),**self.kw))
    def test_costs_and_barrier(self):
        self.assertIsNone(plan(self.x,**dict(self.kw,costs_per_unit=3)))
        self.assertIsNone(plan(replace(self.x,next_barrier=102),**self.kw))
    def test_risk_cap(self):
        self.assertEqual(plan(self.x,**dict(self.kw,max_contracts=10)).contracts,10)
        self.assertIsNone(plan(self.x,**dict(self.kw,risk_budget_usd=.00001)))
    def test_revision(self):
        self.assertIsNone(plan(replace(self.x,failed_revision=7),**self.kw))
        self.assertIsNotNone(plan(replace(self.x,failed_revision=6),**self.kw))
    def test_invalid_input(self):
        self.assertIsNone(plan(replace(self.x,side=True),**self.kw))
        self.assertIsNone(plan(replace(self.x,atr=float("nan")),**self.kw))
    def test_trail(self):
        self.assertEqual(manage(self.pos,self.m,tick=.01).stop,101.5)
    def test_breakeven(self):
        m=replace(self.m,accepted_swing=None,costs_per_unit=.205)
        self.assertEqual(manage(self.pos,m,tick=.01).stop,101.21)
    def test_monotone(self):
        self.assertEqual(manage(replace(self.pos,current_stop=102),self.m,tick=.01).action,"maintain")
    def test_range_failure(self):
        m=replace(self.m,mark=99.5,close=99.5,inside_streak=1)
        self.assertEqual(manage(self.pos,m,tick=.01).reason,"opening_range_failure")
        self.assertEqual(manage(self.pos,replace(m,mark=99.9,close=99.9,inside_streak=2),tick=.01).reason,"opening_range_failure")
    def test_giveback(self):
        m=replace(self.m,mark=101.5,close=101.5,momentum=-.2)
        self.assertEqual(manage(self.pos,m,tick=.01).reason,"opening_momentum_giveback")
    def test_stall(self):
        t=self.p.signal_boundary+1200
        m=replace(self.m,now=t,boundary=t,bars=4,mark=101.1,close=101.1,best_close=101.2,bars_since_progress=3)
        self.assertEqual(manage(self.pos,m,tick=.01).reason,"opening_no_followthrough")
    def test_extend(self):
        pos=replace(self.pos,current_stop=103)
        m=replace(self.m,mark=105,close=105,best_close=105,new_breakout_confirmed=True,next_barrier=107.5)
        self.assertEqual(manage(pos,m,tick=.01).target,107.5)
        self.assertEqual(manage(replace(pos,extensions=2),m,tick=.01).action,"maintain")
        self.assertNotEqual(manage(self.pos,m,tick=.01).action,"update_target")
    def test_near_cutoff(self):
        pos=replace(self.pos,current_stop=102)
        t=self.w.exit_cutoff-1200
        m=replace(self.m,now=t,boundary=t,bars=(t-self.p.signal_boundary)//300,
                  nearer_barrier=104,new_breakout_confirmed=True)
        self.assertEqual(manage(pos,m,tick=.01).target,104)
    def test_cutoff(self):
        m=replace(self.m,now=self.w.exit_cutoff)
        self.assertEqual(manage(self.pos,m,tick=.01).reason,"opening_session_cutoff")
    def test_stale_management(self):
        self.assertEqual(manage(self.pos,replace(self.m,now=self.m.now+300),tick=.01).reason,"stale_completed_bar")
    def test_owner_and_crossed(self):
        self.assertEqual(manage(replace(self.pos,plan=replace(self.p,version="old")),self.m,tick=.01).reason,"strategy_ownership_mismatch")
        self.assertEqual(manage(self.pos,replace(self.m,mark=107),tick=.01).reason,"existing_bracket_crossed_reconcile")
    def test_bad_history(self):
        for m in (replace(self.m,bars=0),replace(self.m,bars=2),replace(self.m,best_close=102),
                  replace(self.m,costs_per_unit=-1)):
            self.assertEqual(manage(self.pos,m,tick=.01).reason,"invalid_or_incomplete_evidence")
