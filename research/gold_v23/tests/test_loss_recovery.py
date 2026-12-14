import unittest
from dataclasses import replace
from research.gold_v23 import loss_recovery as lr
from research.gold_v23 import profit_retention as pr
from research.gold_v23 import arbitration as a
from research.gold_v23 import trend_pullback as tp, swing_continuation as sw
from research.gold_v23 import structure_breakout as sb, volatility_expansion as ve
from research.gold_v23 import vwap_mean_reversion as vw, opening_range_breakout as orb
from research.gold_v23.market_features import Features, Economics
from research.gold_v23.risk_allocation import DemoCapital, RiskPolicy
from research.gold_v23.contracts import EntryPlan
from datetime import date

class LossRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.f=Features(900,905,100,99,2,99.9,100,prior_atr=2,
            ema9=99,ema21=98,hourly_ema20=105,hourly_ema50=95,
            mid_direction=1,adx5=30,adx15=30,macd=.5,prior_macd=.2)
        self.e=Economics(.01,.001,10,10000,.2,.1,0)
        self.t=tp.PullbackSetup(1,100,2,105,95,1,30,99,98,99,99,98,100,96,110,"fresh")
        self.s=sw.SwingSetup(1,100,2,99,98,30,.2,.5,99,100,98,95,99.5,97,108,7)
        self.c=DemoCapital("delta_india_demo","XAUTUSD",1000,1000,20,True,False)
        self.p=RiskPolicy(.01,.2)
        self.old=a.Candidate(tp.FAMILY,600,replace(self.t,setup_id="old"))
        self.new=a.Candidate(tp.FAMILY,900,self.t)
        self.swing=a.Candidate(sw.FAMILY,900,self.s)
    def reviewed(self,c=None,*,trade_id="t",exit_price=99,reason="sl",peak=None,opened=605,closed=700,fee=.2):
        c=c or self.old
        k=lr.key(c)
        p=EntryPlan(k.family,k.version,k.side,c.setup.entry,
            c.setup.entry-k.side*5,c.setup.entry+k.side*10,c.setup.atr,1000,5.4,9.6,.4)
        ep=pr.open_episode(trade_id,p,fill=p.entry,contract_units=.001,opened_at=opened,
              entry_fee_usd=.2,environment="delta_india_demo",symbol="XAUTUSD")
        if peak is not None:
            ep=pr.observe(ep,pr.Quote(opened+1,peak,peak,.2))
        ep=pr.close_episode(ep,pr.ExitFill(closed,exit_price,fee,0,reason))
        return lr.review(ep,c,environment="delta_india_demo",symbol="XAUTUSD")
    def run_recovery(self,m=None,cs=None,**kw):
        return lr.recover(self.f,self.e,[self.new] if cs is None else cs,
            kw.get("capital",self.c),kw.get("policy",self.p),m or lr.Memory(),modes=kw.get("modes"))
    def mem(self,*reviews):
        m=lr.Memory()
        for r in reviews:
            m=lr.remember(m,r)
        return m
    def test_cost_erosion(self):
        self.assertEqual(self.reviewed(exit_price=100.1).label,"cost_erosion")
    def test_giveback(self):
        self.assertEqual(self.reviewed(peak=104).label,"positive_peak_giveback")
    def test_invalidation(self):
        self.assertEqual(self.reviewed(reason="trend_structure_invalidated").label,"strategy_invalidation")
        self.assertEqual(self.reviewed(reason="swing_structure_invalidated").label,"unclassified_loss")
    def test_stall_and_stop(self):
        self.assertEqual(self.reviewed(reason="pullback_time_exit_no_followthrough").label,"no_followthrough")
        self.assertEqual(self.reviewed().label,"protective_stop_loss")
        self.assertEqual(self.reviewed(reason="manual").label,"unclassified_loss")
    def test_win(self):
        self.assertEqual(self.reviewed(exit_price=102).label,"win")
    def test_setup_identity(self):
        self.assertEqual(lr.key(self.new).identity,"fresh")
        self.assertEqual(lr.key(self.swing).identity,7)
        with self.assertRaises(ValueError):
            lr.key(a.Candidate(tp.FAMILY,900,self.s))
    def test_all_six_keys_and_labels(self):
        w=orb.session("london",date(2026,12,14))
        v=vw.Vwap(0,600,100,2,20)
        pv=vw.Vwap(0,300,100,2,10)
        setups=[
            self.old,
            a.Candidate(sw.FAMILY,600,self.s),
            a.Candidate(sb.FAMILY,600,sb.BreakoutSetup(1,100,94,99,2,1.5,98,sb.Bar(98,100.1,97,100,600),7)),
            a.Candidate(ve.FAMILY,600,ve.ExpansionSetup(1,100,97,99,1.8,2,1,1.5,20,4,98,97,100.1,96.9,100,.8,.05,7)),
            a.Candidate(vw.FAMILY,600,vw.ReversionSetup(1,100,pv,v,2,2,18,29,36,97,100,98,98,100.1,97.9,100,.05,7)),
            a.Candidate(orb.FAMILY,600,orb.OrbSetup(1,100,orb.OpeningRange(w,95,99),
                orb.Bar(300,98,99,97,98),orb.Bar(600,98,100,98,100),
                orb.Bar(900,99,100,99,100),900,2,99,.8,.05,7))]
        for c in setups:
            k=lr.key(c)
            self.assertEqual(k.family,c.family)
            r=self.reviewed(c,reason=lr.FAILURE_LABELS[c.family][0])
            self.assertEqual(r.label,"strategy_invalidation")
            self.assertEqual(lr.assess(self.mem(r),c,as_of=905).status,"failed_setup_repeat")
    def test_duplicate_history(self):
        r=self.reviewed()
        with self.assertRaises(ValueError):
            lr.remember(self.mem(r),r)
    def test_repeat_and_fresh(self):
        m=self.mem(self.reviewed())
        self.assertEqual(lr.assess(m,self.old,as_of=905).status,"failed_setup_repeat")
        self.assertEqual(lr.assess(m,self.new,as_of=905).status,"fresh_setup")
    def test_revision_monotone(self):
        old=replace(self.swing,boundary=600)
        m=self.mem(self.reviewed(old))
        for n in (6,7):
            c=replace(self.swing,setup=replace(self.s,swing_revision=n))
            self.assertEqual(lr.assess(m,c,as_of=905).status,"failed_setup_repeat")
        c=replace(self.swing,setup=replace(self.s,swing_revision=8))
        self.assertEqual(lr.assess(m,c,as_of=905).status,"fresh_setup")
    def test_side_scope(self):
        m=self.mem(self.reviewed())
        c=replace(self.old,setup=replace(self.old.setup,side=-1))
        x=lr.assess(m,c,as_of=905)
        self.assertEqual(x.status,"fresh_setup")
        self.assertEqual(x.loss_streak,1)
    def test_strategy_isolation(self):
        m=self.mem(self.reviewed())
        x=lr.assess(m,self.swing,as_of=905)
        self.assertEqual((x.loss_streak,x.risk_factor),(0,1))
    def test_repeated_loss_reduction(self):
        r=self.reviewed()
        m=self.mem(r,replace(r,trade_id="t2",closed_at=800))
        x=lr.assess(m,self.new,as_of=905)
        self.assertEqual((x.loss_streak,x.risk_factor),(2,.60))
    def test_win_resets_streak_not_identity(self):
        r=self.reviewed()
        win=self.reviewed(replace(self.old,setup=replace(self.t,setup_id="win")),
             trade_id="w",opened=705,closed=800,exit_price=102)
        m=self.mem(r,win)
        self.assertEqual(lr.assess(m,self.new,as_of=905).risk_factor,1)
        self.assertEqual(lr.assess(m,self.old,as_of=905).status,"failed_setup_repeat")
    def test_fresh_allocation_no_increase(self):
        x=self.run_recovery()
        self.assertEqual(x.status,"allocated")
        self.assertEqual(x.allocation,x.baseline.allocation)
        y=self.run_recovery(self.mem(self.reviewed()))
        self.assertLess(y.allocation.plan.contracts,x.allocation.plan.contracts)
        self.assertLessEqual(y.allocation.plan.risk_usd,y.allocation.adjusted_budget_usd)
        p=y.baseline.allocation.plan
        q=y.allocation.plan
        self.assertEqual(replace(q,contracts=p.contracts,risk_usd=p.risk_usd,net_reward_usd=p.net_reward_usd),p)
    def test_no_loss_dollar_escalation(self):
        r=self.reviewed()
        a1=self.run_recovery(self.mem(r))
        a2=self.run_recovery(self.mem(replace(r,net_usd=-10000,gross_usd=-9999.6)))
        self.assertEqual(a1.allocation,a2.allocation)
    def test_repeat_filter_other_strategy(self):
        c=replace(self.old,boundary=900)
        x=self.run_recovery(self.mem(self.reviewed()),[c,self.swing])
        self.assertEqual(x.allocation.plan.family,sw.FAMILY)
        self.assertEqual(x.rejected,(tp.FAMILY+":1",))
    def test_duplicate_not_bypassed_by_filter(self):
        c=replace(self.old,boundary=900)
        x=self.run_recovery(self.mem(self.reviewed()),[c,self.new,self.swing])
        self.assertEqual(x.allocation.plan.family,sw.FAMILY)
        self.assertTrue(any(d.reason=="duplicate_candidate" for d in x.baseline.arbitration.diagnostics))
    def test_no_fresh_opportunity(self):
        x=self.run_recovery(self.mem(self.reviewed()),[replace(self.old,boundary=900)])
        self.assertIsNone(x.allocation)
        self.assertEqual(x.status,"no_enabled_opportunity")
    def test_shadow_stays_shadow(self):
        self.assertIsNone(self.run_recovery(modes={tp.FAMILY:"shadow"}).allocation)
    def test_demo_scope(self):
        self.assertEqual(self.run_recovery(capital=replace(self.c,environment="live")).status,"invalid_demo_capital")
    def test_no_round_up(self):
        x=self.run_recovery(self.mem(self.reviewed()),policy=replace(self.p,max_available_margin_fraction=.000006))
        self.assertIsNone(x.allocation)
    def test_future_memory(self):
        x=self.run_recovery(self.mem(replace(self.reviewed(),closed_at=906)))
        self.assertEqual(x.status,"invalid_or_future_memory")
    def test_determinism(self):
        m=self.mem(self.reviewed())
        self.assertEqual(self.run_recovery(m,[self.new,self.swing]),self.run_recovery(m,[self.swing,self.new]))
    def test_closed_review_validation(self):
        p=tp.plan(self.t,**self.e.kwargs())
        ep=pr.open_episode("x",p,fill=100,contract_units=.001,opened_at=605,
            entry_fee_usd=.2,environment="delta_india_demo",symbol="XAUTUSD")
        for candidate,closed in ((self.old,ep),(self.swing,pr.close_episode(ep,pr.ExitFill(700,99,.2,0,"sl")))):
            with self.assertRaises(ValueError):
                lr.review(closed,candidate,environment="delta_india_demo",symbol="XAUTUSD")

