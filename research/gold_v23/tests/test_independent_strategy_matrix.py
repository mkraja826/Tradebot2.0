"""M24 independent scenario matrix; synthetic prices, no historical claims.

Each scenario is exercised separately in both directions through actual
planners/managers and shared advisory risk, retention and recovery code.
"""
import unittest
from dataclasses import dataclass, replace, fields
from datetime import date
from research.gold_v23 import (trend_pullback as tp,swing_continuation as sw,
    structure_breakout as sb,volatility_expansion as ve,vwap_mean_reversion as vw,
    opening_range_breakout as orb,arbitration as a, risk_allocation as ra,
    profit_retention as pr,loss_recovery as lr)
from research.gold_v23.contracts import Position,MarketUpdate,Decision
from research.gold_v23.market_features import Features,Economics,Regime,classify

@dataclass(frozen=True)
class Scenario:
    module: object
    features: Features
    setup: object
    trail: object
    target_update: object
    protected_stop: float
    exit_update: object
    expected_exit: str
    regime: str
    hold_reason: str
    center: float=100.
    cost: float=.3

def scenarios():
    f=Features(600,605,100,99,2,99.9,100,prior_atr=2,
        ema9=99,ema21=98,hourly_ema20=105,hourly_ema50=95,mid_direction=1,
        adx5=30,adx15=30,macd=.5,prior_macd=.2)
    t=tp.PullbackSetup(1,100,2,105,95,1,30,99,98,99,99,98,100,96,110,"initial")
    tm=MarketUpdate(106,106,2,3,106,confirmed_trailing_swing=103)
    yield Scenario(tp,f,t,tm,MarketUpdate(108,108,2,4,108,next_structural_target=115,
        momentum_confirmed=True),103,replace(tm,structure_invalidated=True),
        "trend_structure_invalidated","trend","no_new_pullback_management_action")
    x=sw.SwingSetup(1,100,2,99,98,30,.2,.5,99,100,98,95,99.5,97,108,7)
    m=sw.SwingUpdate(105,105,2,3,105,106,104,102,.3,.5,0)
    yield Scenario(sw,f,x,m,replace(m,mark=106,close=106,best_close=106,
        favorable_extreme=106,atr=3,new_impulse=True,next_target=112),104,
        replace(m,invalidated=True),"swing_structure_invalidated","trend","no_new_swing_management_action")
    bf=replace(f,close=101,prior_close=99.5,ask=101,bid=100.9,prior_atr=1.5)
    x=sb.BreakoutSetup(1,101,94,100,2,1.5,99.5,sb.Bar(99.8,101.1,99.7,101,600),7)
    m=sb.BreakoutUpdate(103,103,2,3,103,2,0)
    yield Scenario(sb,bf,x,m,sb.BreakoutUpdate(105.5,105.5,2,5,105.5,4,0,False,102.5,105,True),
        103.5,sb.BreakoutUpdate(99.5,99.5,2,2,101,0,1),
        "failed_breakout_range_reentry","trend","no_new_breakout_management_action")
    ef=Features(600,605,100.4,99,2.5,100.35,100.4,prior_atr=1.8,
        bandwidth=1.5,prior_bandwidth=1,compression_percentile=20)
    x=ve.ExpansionSetup(1,100.4,97,100,1.8,2.5,1,1.5,20,4,99,97.7,100.5,97.6,100.4,.8,.05,7)
    m=ve.ExpansionUpdate(104,104,2.1,2,1.7,.7,.05,3,104,104.5,0,0)
    yield Scenario(ve,ef,x,m,replace(m,mark=105,close=105,best_close=105,favorable_extreme=105.2,
        atr=3,band_width=2.5,prior_band_width=2,fresh_expansion=True,next_barrier=108),103.5,
        replace(m,mark=99,close=99),"compression_range_reentry","expansion","no_new_expansion_management_action",cost=.1)
    vf=Features(600,605,103,102,2,102.95,103,prior_atr=2,adx5=18,vwap=110,prior_vwap=110)
    pv=vw.Vwap(0,300,110,5,100);v=vw.Vwap(0,600,110,5,120)
    x=vw.ReversionSetup(1,103,pv,v,2,2,18,29,36,100,103,102,102,103.2,101.9,103,.05,7)
    m=vw.ReversionUpdate(107,107,vw.Vwap(0,900,110,5,140),v,2,18,40,44,.05,3,107,0,0,105)
    yield Scenario(vw,vf,x,m,replace(m,vwap=replace(m.vwap,value=109)),104,
        replace(m,mark=99.8,close=99.8),"reversal_extreme_failed","range","no_new_reversion_management_action",center=110,cost=.2)
    w=orb.session("london",date(2026,12,14));b=w.range_end
    of=Features(b+600,b+605,101.1,101,2,100.95,101,vwap=100,sessions=(w,))
    x=orb.OrbSetup(1,101,orb.OpeningRange(w,96,100),orb.Bar(b,98,99.8,97.5,99.5),
        orb.Bar(b+300,99.6,101.1,99.5,101),orb.Bar(b+600,100.9,101.4,100.6,101.1),of.as_of,2,100,.8,.05,7)
    t=b+600+900
    m=orb.OrbUpdate(t,t,103,103,2,101,.7,.05,3,103,0,0,102)
    yield Scenario(orb,of,x,m,replace(m,mark=105,close=105,best_close=105,
        new_breakout_confirmed=True,next_barrier=107.5),103,
        replace(m,mark=99.5,close=99.5,inside_streak=1),
        "opening_range_failure","mixed","no_new_opening_range_action",cost=.2)

# Explicit price reflection keeps the direction-independent timestamps and
# volatility measures unchanged. High/low and bid/ask swap under reflection.
PRICE=set(("entry mark close prior_close hourly_ema20 hourly_ema50 ema9 ema21 prior_ema9 "
    "last_open last_close pullback_extreme structural_target old_impulse old_retracement "
    "impulse retracement target best_close best_completed_close favorable_extreme "
    "confirmed_trailing_swing next_structural_target next_target nearer_target open "
    "next_barrier nearer_barrier recovery_swing accepted_swing value prior_vwap vwap").split())
SIGNED={"side","mid_direction","prior_macd","macd","directional_momentum","momentum"}
PAIRS=(("low","high"),("range_low","range_high"),("compression_low","compression_high"),
       ("consolidation_low","consolidation_high"),("prior_low","prior_high"),("bid","ask"))
NESTED={"breakout","retest","acceptance","range","prior","prior_bar","last_inside","vwap","prior_vwap"}
def mirror(obj,center):
    data={f.name:getattr(obj,f.name) for f in fields(obj)}
    out={}
    reflect=lambda v:None if v is None else round(2*center-v,10)
    for lo,hi in PAIRS:
        if lo in data and hi in data:
            out[lo],out[hi]=reflect(data[hi]),reflect(data[lo])
    for k,v in data.items():
        if k in out or v is None: continue
        if k in NESTED and hasattr(v,"__dataclass_fields__"): out[k]=mirror(v,center)
        elif k in PRICE: out[k]=reflect(v)
        elif k in SIGNED: out[k]=-v
        elif k in ("rsi","prior_rsi"): out[k]=100-v
    # ORB first bar is called prior_bar or prior_inside depending on version.
    for k,v in data.items():
        if isinstance(v,(sb.Bar,orb.Bar,orb.OpeningRange,vw.Vwap)):
            out[k]=mirror(v,center)
    return replace(obj,**out)

def directed(case,side):
    if side==1:return case
    return replace(case,features=mirror(case.features,case.center),setup=mirror(case.setup,case.center),
        trail=mirror(case.trail,case.center),target_update=mirror(case.target_update,case.center),
        protected_stop=round(2*case.center-case.protected_stop,10),exit_update=mirror(case.exit_update,case.center))

class Matrix(unittest.TestCase):
    def prepared(self,case,side):
        c=directed(case,side);m=c.module
        e=Economics(.01,.001,10,10000,c.cost,0,0)
        candidate=a.Candidate(m.FAMILY,c.features.boundary,c.setup)
        p=m.plan(c.setup,**e.kwargs())
        self.assertIsNotNone(p)
        return c,e,candidate,p,Position(p,p.entry,p.stop,p.target)
    def checks(self,case,side,category):
        c,e,k,p,pos=self.prepared(case,side);m=c.module;s=side
        if category=="entry_economics":
            self.assertEqual((p.family,p.version,p.side),(m.FAMILY,m.VERSION,s))
            self.assertGreater(s*(p.entry-p.stop),0);self.assertGreater(s*(p.target-p.entry),0)
            self.assertAlmostEqual(p.risk_usd,(s*(p.entry-p.stop)+e.costs)*p.contracts*e.contract_units)
            self.assertAlmostEqual(p.net_reward_usd,(s*(p.target-p.entry)-e.costs)*p.contracts*e.contract_units)
            self.assertLessEqual(p.risk_usd,e.risk_budget_usd)
            self.assertGreater(p.net_reward_usd,0)
        elif category=="adaptive_stop":
            d=m.manage(pos,c.trail,tick=e.tick)
            self.assertEqual(d.action,"update_stop")
            self.assertGreater(s*(d.stop-p.stop),0)
            self.assertGreater(s*(c.trail.mark-d.stop),0)
            self.assertNotEqual(m.manage(replace(pos,current_stop=d.stop),c.trail,tick=e.tick).action,"update_stop")
        elif category=="adaptive_target":
            pos=replace(pos,current_stop=c.protected_stop)
            d=m.manage(pos,c.target_update,tick=e.tick)
            self.assertEqual(d.action,"update_target")
            self.assertGreater(s*(d.target-c.target_update.mark),0)
            self.assertGreater(s*(d.target-pos.current_stop),0)
            self.assertGreater(s*(p.target-d.target) if m is vw else s*(d.target-p.target),0)
            if m is not vw:
                self.assertNotEqual(m.manage(replace(pos,extensions=2),c.target_update,tick=e.tick).action,"update_target")
        elif category=="exit_and_ownership":
            d=m.manage(pos,c.exit_update,tick=e.tick)
            self.assertEqual((d.action,d.reason),("close",c.expected_exit))
            d=m.manage(replace(pos,plan=replace(p,version="foreign")),c.trail,tick=e.tick)
            self.assertEqual(d.reason,"strategy_ownership_mismatch")
            d=m.manage(pos,replace(c.trail,mark=p.target),tick=e.tick)
            self.assertEqual(d.reason,"existing_bracket_crossed_reconcile")
        elif category=="cost_and_edges":
            self.assertIsNone(m.plan(c.setup,**replace(e,commission=100).kwargs()))
            self.assertIsNone(m.plan(c.setup,**replace(e,risk_budget_usd=1e-9).kwargs()))
            self.assertIsNone(m.plan(replace(c.setup,atr=float("nan")),**e.kwargs()))
            self.assertEqual(m.plan(c.setup,**replace(e,max_contracts=1).kwargs()).contracts,1)
            self.assertEqual(m.manage(pos,replace(c.trail,mark=float("nan")),tick=e.tick).action,"maintain")
        elif category=="regime_score_matrix":
            idx=a.FAMILIES.index(m.FAMILY)
            for regime in ("trend","range","compression","expansion","mixed"):
                expected=a.FIT[regime][idx]
                base=Regime(regime,0,(),False,())
                points,fit=a.score(m.FAMILY,s,base,2,.9)
                self.assertEqual(fit,expected)
                self.assertEqual(points,round((30+22.5+.3*expected)*100))
                opposite=replace(base,trend_side=-s)
                thin=replace(opposite,thin_liquidity=True)
                _,fit2=a.score(m.FAMILY,s,opposite,2,.9)
                self.assertEqual(fit2,expected if m is vw else max(0,expected-20))
                _,fit3=a.score(m.FAMILY,s,thin,2,.9)
                self.assertEqual(fit3,max(0,fit2-25))
                if m is orb:
                    _,fit4=a.score(m.FAMILY,s,replace(base,active_openings=("london",)),2,.9)
                    self.assertEqual(fit4,max(expected,90))
        elif category=="regime_arbitration_risk":
            self.assertEqual(classify(c.features).primary,c.regime)
            r=a.arbitrate(c.features,e,[k]);self.assertIsNotNone(r.selected,r.diagnostics)
            self.assertEqual(r.selected.plan,p)
            self.assertIsNone(a.arbitrate(c.features,e,[k],modes={m.FAMILY:"shadow"}).selected)
            self.assertIsNone(a.arbitrate(c.features,e,[k],modes={m.FAMILY:"disabled"}).selected)
            cap=ra.DemoCapital("delta_india_demo","XAUTUSD",1000,1000,20,True,False)
            r=ra.allocate(c.features,e,[k],cap,ra.RiskPolicy(.01,.2))
            self.assertIsNotNone(r.allocation)
            self.assertLessEqual(r.allocation.plan.contracts,p.contracts)
            self.assertLessEqual(r.allocation.plan.risk_usd,r.allocation.adjusted_budget_usd+1e-8)
            self.assertEqual((r.allocation.plan.stop,r.allocation.plan.target),(p.stop,p.target))
            self.assertIsNone(ra.allocate(c.features,e,[k],replace(cap,environment="live"),ra.RiskPolicy(.01,.2)).allocation)
        elif category in ("retention","loss_recovery"):
            opened=c.features.as_of
            ep=pr.open_episode("matrix",p,fill=p.entry,contract_units=e.contract_units,
                opened_at=opened,entry_fee_usd=.05,environment="delta_india_demo",symbol="XAUTUSD")
            distance=s*(p.target-p.entry);units=ep.units
            def q(at,price):
                return pr.Quote(at,price if s==1 else price-.01,price+.01 if s==1 else price,.05)
            ep=pr.observe(ep,q(opened+1,p.entry-s*.1))
            ep=pr.observe(ep,q(opened+2,p.entry+s*.9*distance))
            ep=pr.observe(ep,q(opened+3,p.entry+s*.8*distance))
            if category=="retention":
                v=pr.metrics(ep)
                self.assertAlmostEqual(v.mfe_usd,.9*distance*units)
                self.assertAlmostEqual(v.mae_usd,.1*units)
                self.assertAlmostEqual(v.net_usd,.8*distance*units-.1)
                self.assertAlmostEqual(v.giveback_usd,.1*distance*units)
                suggestion=pr.protection(ep,pos,timestamp=opened+3,mark=ep.last_exit_price,tick=.01,
                    minimum_gap=.02,strategy_decision=Decision("maintain",c.hold_reason))
                self.assertEqual(suggestion.status,"proposed")
                self.assertGreater(s*(suggestion.suggested_stop-pos.current_stop),0)
                self.assertGreater(suggestion.estimated_locked_net_usd,0)
                self.assertEqual(pr.protection(ep,pos,timestamp=opened+3,mark=ep.last_exit_price,tick=.01,
                    minimum_gap=.02,strategy_decision=Decision("close",c.expected_exit)).status,"originating_strategy_priority")
            else:
                ep=pr.close_episode(ep,pr.ExitFill(opened+4,p.entry-s*.2,.05,0,"sl"))
                review=lr.review(ep,k,environment="delta_india_demo",symbol="XAUTUSD")
                self.assertEqual(review.label,"positive_peak_giveback")
                memory=lr.remember(lr.Memory(),review)
                self.assertEqual(lr.assess(memory,k,as_of=opened+4).status,"failed_setup_repeat")
                field=lr.IDENTITY[m.FAMILY];identity=getattr(c.setup,field)
                fresh=replace(k,setup=replace(c.setup,**{field:identity+"-fresh" if isinstance(identity,str) else identity+1}))
                self.assertEqual(lr.assess(memory,fresh,as_of=opened+4).status,"fresh_setup")
                self.assertLess(lr.assess(memory,fresh,as_of=opened+4).risk_factor,1)
                self.assertEqual(lr.assess(memory,replace(k,setup=replace(c.setup,side=-s)),as_of=opened+4).status,"fresh_setup")
                # At the next scan time in the same completed-bar interval, a
                # deliberately new synthetic setup identity exercises recovery.
                f=replace(c.features,as_of=opened+5)
                if m is orb: fresh=replace(fresh,setup=replace(fresh.setup,as_of=f.as_of))
                cap=ra.DemoCapital("delta_india_demo","XAUTUSD",1000,1000,20,True,False)
                policy=ra.RiskPolicy(.01,.2)
                out=lr.recover(f,e,[fresh],cap,policy,memory)
                self.assertIsNotNone(out.allocation,out.status)
                self.assertLess(out.allocation.plan.contracts,out.baseline.allocation.plan.contracts)
                self.assertLessEqual(out.allocation.plan.risk_usd,out.baseline.allocation.plan.risk_usd)
                self.assertEqual((out.allocation.plan.stop,out.allocation.plan.target),(p.stop,p.target))

CATEGORIES=("entry_economics","adaptive_stop","adaptive_target","exit_and_ownership","cost_and_edges",
            "regime_arbitration_risk","retention","loss_recovery","regime_score_matrix")
def make_test(case,side,category):
    def test(self): self.checks(case,side,category)
    return test
for case in scenarios():
    for side in (1,-1):
        for category in CATEGORIES:
            name="test_"+case.module.FAMILY.removeprefix("mark_")+"_"+("long" if side==1 else "short")+"_"+category
            setattr(Matrix,name,make_test(case,side,category))


class BoundaryTests(unittest.TestCase):
    def test_pullback_cost_rounding_long(self):
        c=next(scenarios())
        p=tp.plan(c.setup,**Economics(.01,.001,10,10000,.3,0,0).kwargs())
        d=tp.manage(Position(p,p.entry,p.stop,p.target),
            replace(c.trail,confirmed_trailing_swing=None,costs_per_unit=.305),tick=.01)
        self.assertEqual(d.action,"update_stop")
        self.assertGreaterEqual(d.stop-p.entry+.00000001,.305)
    def test_pullback_cost_rounding_short(self):
        c=directed(next(scenarios()),-1)
        p=tp.plan(c.setup,**Economics(.01,.001,10,10000,.3,0,0).kwargs())
        d=tp.manage(Position(p,p.entry,p.stop,p.target),
            replace(c.trail,confirmed_trailing_swing=None,costs_per_unit=.305),tick=.01)
        self.assertEqual(d.action,"update_stop")
        self.assertGreaterEqual(p.entry-d.stop+.00000001,.305)
