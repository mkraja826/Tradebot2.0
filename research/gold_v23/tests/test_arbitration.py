import unittest
from dataclasses import replace
from datetime import date
from itertools import permutations
from unittest.mock import patch
from research.gold_v23 import arbitration as a
from research.gold_v23.market_features import Features,Economics,classify
from research.gold_v23 import trend_pullback as tp,swing_continuation as sw
from research.gold_v23 import structure_breakout as sb,volatility_expansion as ve
from research.gold_v23 import vwap_mean_reversion as vw,opening_range_breakout as orb

class ArbitrationTests(unittest.TestCase):
    def setUp(self):
        self.f=Features(600,605,100,99,2,99.9,100,
            ema9=99,ema21=98,hourly_ema20=105,hourly_ema50=95,
            mid_direction=1,adx5=30,adx15=30,macd=.5,prior_macd=.2)
        self.e=Economics(.01,.001,10,10000,.2,.1,0)
        self.t=tp.PullbackSetup(1,100,2,105,95,1,30,99,98,99,99,98,100,96,110,"a")
        self.s=sw.SwingSetup(1,100,2,99,98,30,.2,.5,99,100,98,95,99.5,97,108,7)
    def candidate(self,mod,x,f=None):
        return a.Candidate(mod.FAMILY,(f or self.f).boundary,x)
    def both(self):
        return [self.candidate(tp,self.t),self.candidate(sw,self.s)]
    def test_registry(self):
        self.assertEqual(len(a.REGISTRY),6)
        self.assertEqual(len(set(a.FAMILIES)),6)
    def test_trend_and_swing_real_planners(self):
        r=a.arbitrate(self.f,self.e,self.both())
        self.assertEqual(r.status,"selected")
        self.assertEqual({x.family for x in r.ranked},{tp.FAMILY,sw.FAMILY})
        self.assertEqual(r.regime.primary,"trend")
        self.assertEqual(r.execution_effect,"none")
        self.assertEqual(r.ranked[0],r.selected)
        for x in r.ranked:
            self.assertGreater(x.plan.net_reward_usd,0)
            self.assertLessEqual(x.plan.risk_usd,self.e.risk_budget_usd)
            self.assertEqual(x.plan, a._LOOKUP[x.family][2](
                self.t if x.family==tp.FAMILY else self.s,**self.e.kwargs()))
    def test_structure_real_planner(self):
        f=replace(self.f,close=101,prior_close=99.5,ask=101,bid=100.9,prior_atr=1.5)
        x=sb.BreakoutSetup(1,101,94,100,2,1.5,99.5,sb.Bar(99.8,101.1,99.7,101,600),7)
        r=a.arbitrate(f,self.e,[self.candidate(sb,x,f)])
        self.assertEqual(r.selected.family,sb.FAMILY)
        self.assertEqual(r.selected.plan.range_high,100)
    def test_expansion_real_planner(self):
        f=Features(600,605,100.4,99,2.5,100.35,100.4,
                   prior_atr=1.8,bandwidth=1.5,prior_bandwidth=1,compression_percentile=20)
        x=ve.ExpansionSetup(1,100.4,97,100,1.8,2.5,1,1.5,20,4,99,97.7,100.5,97.6,100.4,.8,.05,7)
        r=a.arbitrate(f,replace(self.e,commission=.05,adverse_execution=.05),[self.candidate(ve,x,f)])
        self.assertEqual(r.regime.primary,"expansion")
        self.assertEqual(r.selected.family,ve.FAMILY)
    def test_vwap_real_planner(self):
        f=Features(600,605,103,102,2,102.95,103,prior_atr=2,adx5=18,vwap=110,prior_vwap=110)
        x=vw.ReversionSetup(1,103,vw.Vwap(0,300,110,5,100),vw.Vwap(0,600,110,5,120),
            2,2,18,29,36,100,103,102,102,103.2,101.9,103,.05,7)
        r=a.arbitrate(f,self.e,[self.candidate(vw,x,f)])
        self.assertEqual(r.regime.primary,"range")
        self.assertEqual(r.selected.family,vw.FAMILY)
    def test_orb_real_planner(self):
        w=orb.session("london",date(2026,12,14))
        t=w.range_end
        f=Features(t+600,t+605,101.1,101,2,100.95,101,vwap=100,sessions=(w,))
        x=orb.OrbSetup(1,101,orb.OpeningRange(w,96,100),orb.Bar(t,98,99.8,97.5,99.5),
             orb.Bar(t+300,99.6,101.1,99.5,101),orb.Bar(t+600,100.9,101.4,100.6,101.1),
             f.as_of,2,100,.8,.05,7)
        r=a.arbitrate(f,self.e,[self.candidate(orb,x,f)])
        self.assertEqual(r.selected.family,orb.FAMILY)
        self.assertEqual(r.regime.active_openings,("london",))
        self.assertGreaterEqual(r.selected.regime_fit,90)
    def test_short(self):
        f=Features(600,605,100,101,2,100,100.1,ema9=101,ema21=102,
            hourly_ema20=95,hourly_ema50=105,mid_direction=-1,adx5=30,adx15=30,
            macd=-.5,prior_macd=-.2)
        x=sw.SwingSetup(-1,100,2,101,102,30,-.2,-.5,101,100,102,105,100.5,103,92,7)
        self.assertEqual(a.arbitrate(f,self.e,[self.candidate(sw,x,f)]).selected.side,-1)
    def test_determinism(self):
        base=a.arbitrate(self.f,self.e,self.both())
        for seq in permutations(self.both()):
            self.assertEqual(a.arbitrate(self.f,self.e,seq),base)
    def test_tie_break(self):
        with patch.object(a,"score",return_value=(5000,50)),patch.object(a,"economics",return_value=(2,.9)):
            r=a.arbitrate(self.f,self.e,list(reversed(self.both())))
            self.assertEqual(r.selected.family,tp.FAMILY)
    def test_disabled_shadow(self):
        r=a.arbitrate(self.f,self.e,self.both(),modes={tp.FAMILY:"shadow",sw.FAMILY:"disabled"})
        self.assertIsNone(r.selected)
        self.assertEqual(r.ranked[0].mode,"shadow")
        self.assertEqual(r.diagnostics[0].reason,"disabled")
    def test_shadow_cannot_win(self):
        base=a.arbitrate(self.f,self.e,self.both())
        r=a.arbitrate(self.f,self.e,self.both(),modes={base.selected.family:"shadow"})
        self.assertNotEqual(r.selected.family,base.selected.family)
        self.assertEqual(r.ranked[0].family,base.selected.family)
    def test_duplicate_isolation(self):
        r=a.arbitrate(self.f,self.e,self.both()+[self.candidate(tp,self.t)])
        self.assertEqual(r.selected.family,sw.FAMILY)
        self.assertEqual(r.diagnostics[0].reason,"duplicate_candidate")
    def test_missing_optional_feature(self):
        f=replace(self.f,macd=None)
        r=a.arbitrate(f,self.e,self.both())
        self.assertEqual(r.selected.family,tp.FAMILY)
        self.assertEqual(r.diagnostics[0].reason,"snapshot_mismatch_or_missing_feature")
    def test_snapshot_mismatch(self):
        for x in (replace(self.s,atr=3),replace(self.s,entry=100.1),replace(self.s,close=100.1)):
            r=a.arbitrate(self.f,self.e,[self.candidate(sw,x),self.candidate(tp,self.t)])
            self.assertEqual(r.selected.family,tp.FAMILY)
    def test_stale_candidate(self):
        r=a.arbitrate(self.f,self.e,[a.Candidate(sw.FAMILY,300,self.s)])
        self.assertIsNone(r.selected)
        self.assertEqual(r.diagnostics[0].reason,"snapshot_mismatch_or_missing_feature")
    def test_invalid_shared(self):
        for f in (replace(self.f,as_of=900),replace(self.f,atr=float("nan")),replace(self.f,bid=101)):
            self.assertEqual(a.arbitrate(f,self.e,self.both()).status,"invalid_features")
    def test_invalid_cost(self):
        self.assertEqual(a.arbitrate(self.f,replace(self.e,commission=-1),self.both()).status,"invalid_economics")
    def test_declined_setup(self):
        r=a.arbitrate(self.f,self.e,[self.candidate(sw,replace(self.s,failed_revision=7))])
        self.assertEqual(r.diagnostics[0].reason,"strategy_declined")
    def test_cost_recalculation(self):
        p=tp.plan(self.t,**self.e.kwargs())
        self.assertIsNotNone(a.economics(p,self.e,self.f,tp.FAMILY,tp.VERSION,1))
        self.assertIsNone(a.economics(replace(p,net_reward_usd=p.net_reward_usd+1),self.e,self.f,tp.FAMILY,tp.VERSION,1))
        self.assertIsNone(a.economics(replace(p,costs_per_unit=0),self.e,self.f,tp.FAMILY,tp.VERSION,1))
    def test_fee_penalty(self):
        r=a.arbitrate(self.f,self.e,self.both())
        hi=a.arbitrate(self.f,replace(self.e,commission=.4),self.both())
        for x in hi.ranked:
            prev=next(p for p in r.ranked if p.family==x.family)
            self.assertLess(x.score,prev.score)
            self.assertLess(x.fee_efficiency,prev.fee_efficiency)
        self.assertIsNone(a.arbitrate(self.f,replace(self.e,commission=20),self.both()).selected)
    def test_regime_priors(self):
        f=replace(self.f,bandwidth=.8,prior_bandwidth=1,compression_percentile=20)
        self.assertEqual(classify(f).primary,"compression")
        f=Features(600,605,100,99,2,99.9,100)
        self.assertEqual(classify(f).primary,"mixed")
        reg=classify(self.f)
        self.assertGreater(a.score(sw.FAMILY,1,reg,2,.9)[0],a.score(sw.FAMILY,-1,reg,2,.9)[0])
        wide=classify(replace(self.f,bid=99))
        self.assertTrue(wide.thin_liquidity)
        self.assertLess(a.score(sw.FAMILY,1,wide,2,.9)[0],a.score(sw.FAMILY,1,reg,2,.9)[0])
    def test_wrong_type_unknown(self):
        r=a.arbitrate(self.f,self.e,[a.Candidate("other",600,self.s),
            a.Candidate(tp.FAMILY,600,self.s),self.candidate(sw,self.s)])
        self.assertEqual(r.selected.family,sw.FAMILY)
        self.assertEqual(len(r.diagnostics),2)
    def test_invalid_modes(self):
        self.assertEqual(a.arbitrate(self.f,self.e,self.both(),modes={tp.FAMILY:"weird"}).status,"invalid_modes")
    def test_planner_exception_isolation(self):
        original=a._LOOKUP[tp.FAMILY]
        def broken(*args,**kwargs):
            raise ValueError("broken research input")
        with patch.dict(a._LOOKUP,{tp.FAMILY:(original[0],original[1],broken)}):
            r=a.arbitrate(self.f,self.e,self.both())
        self.assertEqual(r.selected.family,sw.FAMILY)
        self.assertEqual(r.diagnostics[0].reason,"candidate_evaluation_error")
    def test_no_candidates(self):
        r=a.arbitrate(self.f,self.e,[])
        self.assertEqual(r.status,"no_enabled_opportunity")
        self.assertEqual(r.ranked,())

