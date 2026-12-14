import unittest
from dataclasses import replace
from unittest.mock import patch
from research.gold_v23 import risk_allocation as ra
from research.gold_v23 import arbitration as a
from research.gold_v23 import trend_pullback as tp, swing_continuation as sw
from research.gold_v23.market_features import Features, Economics

class RiskAllocationTests(unittest.TestCase):
    def setUp(self):
        self.f=Features(600,605,100,99,2,99.9,100,prior_atr=2,
            ema9=99,ema21=98,hourly_ema20=105,hourly_ema50=95,
            mid_direction=1,adx5=30,adx15=30,macd=.5,prior_macd=.2)
        self.e=Economics(.01,.001,10,10000,.2,.1,0)
        self.t=tp.PullbackSetup(1,100,2,105,95,1,30,99,98,99,99,98,100,96,110,"a")
        self.s=sw.SwingSetup(1,100,2,99,98,30,.2,.5,99,100,98,95,99.5,97,108,7)
        self.c=ra.DemoCapital("delta_india_demo","XAUTUSD",1000,1000,20,True,False)
        self.p=ra.RiskPolicy(.01,.2)
    def run_alloc(self,*,f=None,e=None,c=None,p=None,cs=None,modes=None):
        return ra.allocate(f or self.f,e or self.e,
            [a.Candidate(tp.FAMILY,600,self.t)] if cs is None else cs,
            c or self.c,p or self.p,modes=modes)
    def test_allocation(self):
        r=self.run_alloc()
        self.assertEqual(r.status,"allocated")
        x=r.allocation
        self.assertLessEqual(x.plan.risk_usd,x.adjusted_budget_usd)
        self.assertLessEqual(x.estimated_margin_usd+x.estimated_cost_usd,x.margin_budget_usd)
        self.assertGreater(x.plan.contracts,0)
        self.assertEqual(r.execution_effect,"none")
    def test_preserve_original(self):
        r=self.run_alloc()
        p=r.arbitration.selected.plan
        q=r.allocation.plan
        self.assertEqual(replace(q,contracts=p.contracts,risk_usd=p.risk_usd,
                                 net_reward_usd=p.net_reward_usd),p)
        self.assertLessEqual(q.contracts,p.contracts)
    def test_strategy_weights(self):
        self.assertEqual(set(dict(ra.WEIGHTS)),set(a.FAMILIES))
        self.assertEqual(len(ra.WEIGHTS),6)
        self.assertTrue(self.p.valid())
        for family,weight in ra.WEIGHTS:
            self.assertTrue(0<weight<=1)
        r=self.run_alloc(cs=[a.Candidate(sw.FAMILY,600,self.s)])
        self.assertEqual(r.allocation.family_weight,.9)
    def test_custom_weight(self):
        weights=tuple((k,.5 if k==tp.FAMILY else v) for k,v in ra.WEIGHTS)
        r=self.run_alloc(p=replace(self.p,strategy_weights=weights))
        self.assertLess(r.allocation.plan.contracts,self.run_alloc().allocation.plan.contracts)
    def test_score_monotonic(self):
        self.assertEqual(ra.score_factor(0),.25)
        self.assertEqual(ra.score_factor(10000),1.)
        self.assertLess(ra.score_factor(1000),ra.score_factor(8000))
        with self.assertRaises(ValueError):
            ra.score_factor(10001)
    def test_score_changes_size(self):
        with patch.object(a,"score",return_value=(2000,50)):
            lo=self.run_alloc().allocation
        with patch.object(a,"score",return_value=(9000,50)):
            hi=self.run_alloc().allocation
        self.assertGreater(hi.plan.contracts,lo.plan.contracts)
    def test_volatility_scaling(self):
        self.assertEqual(ra.volatility_factor(replace(self.f,prior_atr=1)),.5)
        self.assertEqual(ra.volatility_factor(replace(self.f,prior_atr=4)),1.)
        self.assertEqual(ra.volatility_factor(replace(self.f,prior_atr=.01)),.35)
        lo=self.run_alloc(f=replace(self.f,prior_atr=1)).allocation
        self.assertLess(lo.plan.contracts,self.run_alloc().allocation.plan.contracts)
    def test_missing_volatility_reference(self):
        x=self.run_alloc(f=replace(self.f,prior_atr=None)).allocation
        self.assertEqual(x.volatility_factor,.75)
    def test_wide_spread(self):
        x=self.run_alloc(f=replace(self.f,bid=99)).allocation
        self.assertEqual(x.spread_factor,.5)
        self.assertLess(x.plan.contracts,self.run_alloc().allocation.plan.contracts)
    def test_fee_accounting(self):
        x=self.run_alloc().allocation
        q=x.plan.contracts
        self.assertAlmostEqual(x.estimated_cost_usd,q*.001*.3)
        self.assertAlmostEqual(x.plan.risk_usd,q*.001*(100-95.2+.3))
        self.assertAlmostEqual(x.plan.net_reward_usd,q*.001*(110-100-.3))
    def test_higher_fee_reduces_size(self):
        lo=self.run_alloc().allocation
        hi=self.run_alloc(e=replace(self.e,commission=.4)).allocation
        self.assertLess(hi.plan.contracts,lo.plan.contracts)
        self.assertIsNone(self.run_alloc(e=replace(self.e,commission=20)).allocation)
    def test_funding_and_slippage(self):
        e=replace(self.e,funding=.05,adverse_execution=.15)
        x=self.run_alloc(e=e).allocation
        self.assertAlmostEqual(x.estimated_cost_usd,x.plan.contracts*.001*.4)
    def test_margin_cap(self):
        r=self.run_alloc(c=replace(self.c,available_margin_usd=5))
        self.assertIn("available_margin",r.allocation.limiting_caps)
        self.assertLessEqual(r.allocation.estimated_margin_usd+r.allocation.estimated_cost_usd,1.)
    def test_leverage_not_changed(self):
        x=self.run_alloc(c=replace(self.c,available_margin_usd=10,leverage=5)).allocation
        y=self.run_alloc(c=replace(self.c,available_margin_usd=10,leverage=20)).allocation
        self.assertLess(x.plan.contracts,y.plan.contracts)
        self.assertAlmostEqual(x.estimated_margin_usd,x.notional_usd/5)
    def test_equity_cap(self):
        x=self.run_alloc(c=replace(self.c,equity_usd=100,available_margin_usd=100)).allocation
        self.assertEqual(x.base_budget_usd,1.)
        self.assertLessEqual(x.plan.risk_usd,1.)
    def test_original_economics_budget(self):
        x=self.run_alloc(e=replace(self.e,risk_budget_usd=2)).allocation
        self.assertEqual(x.base_budget_usd,2.)
    def test_quantity_cap(self):
        x=self.run_alloc(e=replace(self.e,max_contracts=5)).allocation
        self.assertLessEqual(x.plan.contracts,5)
    def test_insufficient_margin(self):
        r=self.run_alloc(c=replace(self.c,available_margin_usd=0))
        self.assertEqual(r.status,"insufficient_budget_for_one_contract")
        self.assertIsNone(r.allocation)
    def test_demo_only(self):
        for c in (replace(self.c,environment="live"),replace(self.c,symbol="BTCUSD"),
                  replace(self.c,leverage=21),replace(self.c,leverage=float("nan")),
                  replace(self.c,available_margin_usd=1001)):
            self.assertEqual(self.run_alloc(c=c).status,"invalid_demo_capital")
    def test_flat_only(self):
        for c in (replace(self.c,flat=False),replace(self.c,pending_entry=True)):
            self.assertEqual(self.run_alloc(c=c).status,"existing_exposure_or_pending_entry")
    def test_invalid_policy(self):
        for p in (replace(self.p,max_equity_risk_fraction=0),
                  replace(self.p,max_available_margin_fraction=1.1),
                  replace(self.p,strategy_weights=ra.WEIGHTS[:-1]),
                  replace(self.p,strategy_weights=ra.WEIGHTS[:-1]+(ra.WEIGHTS[0],))):
            self.assertEqual(self.run_alloc(p=p).status,"invalid_risk_policy")
    def test_no_candidate(self):
        self.assertEqual(self.run_alloc(cs=[]).status,"no_enabled_opportunity")
    def test_shadow_not_allocated(self):
        self.assertIsNone(self.run_alloc(modes={tp.FAMILY:"shadow"}).allocation)
    def test_no_fallback_on_margin(self):
        cs=[a.Candidate(tp.FAMILY,600,self.t),a.Candidate(sw.FAMILY,600,self.s)]
        r=self.run_alloc(cs=cs,c=replace(self.c,available_margin_usd=0))
        self.assertIsNotNone(r.arbitration.selected)
        self.assertIsNone(r.allocation)
    def test_short(self):
        f=Features(600,605,100,101,2,100,100.1,prior_atr=2,ema9=101,ema21=102,
                   hourly_ema20=95,hourly_ema50=105,mid_direction=-1,adx5=30,adx15=30,
                   macd=-.5,prior_macd=-.2)
        x=sw.SwingSetup(-1,100,2,101,102,30,-.2,-.5,101,100,102,105,100.5,103,92,7)
        r=self.run_alloc(f=f,cs=[a.Candidate(sw.FAMILY,600,x)])
        self.assertEqual(r.allocation.plan.side,-1)
        self.assertGreater(r.allocation.plan.risk_usd,0)
    def test_determinism(self):
        cs=[a.Candidate(tp.FAMILY,600,self.t),a.Candidate(sw.FAMILY,600,self.s)]
        self.assertEqual(self.run_alloc(cs=cs),self.run_alloc(cs=list(reversed(cs))))

