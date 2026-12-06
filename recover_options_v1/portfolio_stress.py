"""Deterministic offline portfolio stress audit. No live data, credentials,
order requests, sizing recommendations, or exchange margin estimates."""
import argparse,itertools,json,math,unittest
from strategies import Leg,metrics
from volatility import price
ASSETS={"BTC":(60000.,.001),"ETH":(3000.,.01)}
RECIPES={
 "iron_condor":(("P",.94,1),("P",.97,-1),("C",1.03,-1),("C",1.06,1)),
 "iron_butterfly":(("P",.94,1),("P",1.,-1),("C",1.,-1),("C",1.06,1)),
 "bull_put_credit":(("P",.94,1),("P",.97,-1)),
 "bear_call_credit":(("C",1.03,-1),("C",1.06,1)),
 "bull_call_debit":(("C",1.,1),("C",1.03,-1)),
 "bear_put_debit":(("P",1.,1),("P",.97,-1)),
 "long_straddle":(("C",1.,1),("P",1.,1)),
 "long_strangle":(("C",1.03,1),("P",.97,1))}
IV=.65
T=3/365
BASE_SPREAD=.02
FEE_RATE=.0001
SHOCKS=tuple(itertools.product((.6,.8,.9,1.,1.1,1.2,1.4),(.5,1.,2.),(.0,.1,.4),(.05,.5,1.)))

def quote(leg,s,t,iv,spread):
    if not all(math.isfinite(x) for x in (s,t,iv,spread)) or min(s,t,iv)<=0 or not 0<=spread<=1:raise ValueError("invalid scenario")
    mid=max(0.,price(s,leg.strike,t,iv,leg.kind=="C"))
    return max(0.,mid*(1-spread/2)),mid*(1+spread/2)

def fixture(asset,name):
    s,m=ASSETS[asset]
    ls=[]
    for k,strike,q in RECIPES[name]:
        l=Leg(k,s*strike,2*q,1.,m)
        bid,ask=quote(l,s,T,IV,BASE_SPREAD)
        ls.append(Leg(k,l.strike,l.qty,ask if q>0 else bid,m))
    return s,tuple(ls)

def fee(s,l,n):return FEE_RATE*s*l.multiplier*n

def state_cash(legs,remaining,spot):
    if len(remaining)!=len(legs) or any(type(n) is not int or not 0<=n<=abs(l.qty) for l,n in zip(legs,remaining)):raise ValueError("invalid residual quantities")
    cash=-sum(l.qty*l.multiplier*l.premium+fee(spot,l,abs(l.qty)) for l in legs)
    for l,n in zip(legs,remaining):
        done=abs(l.qty)-n;bid,ask=quote(l,spot,T,IV,BASE_SPREAD)
        cash+=(done*l.multiplier*bid if l.qty>0 else -done*l.multiplier*ask)-fee(spot,l,done)
    return cash

def expiry_bound(legs,remaining,cash):
    # Excludes future settlement fees; all completed exits booked at fixture quotes.
    slope=sum(n*l.multiplier*(1 if l.qty>0 else -1) for l,n in zip(legs,remaining) if l.kind=="C")
    vals=[cash+sum(n*l.multiplier*(1 if l.qty>0 else -1)*max(0,s-l.strike if l.kind=="C" else l.strike-s)
              for l,n in zip(legs,remaining)) for s in sorted({0.,*(l.strike for l in legs)})]
    return None if slope < -1e-12 else max(0.,-min(vals))

def mark_pnl(legs,remaining,cash,spot,shock):
    p,v,w,t=shock;s=spot*p
    result=cash
    for l,n in zip(legs,remaining):
        bid,ask=quote(l,s,T*t,IV*v,w)
        result+=(n*l.multiplier*bid if l.qty>0 else -n*l.multiplier*ask)-fee(s,l,n)
    return result

def audit(asset,name):
    s,legs=fixture(asset,name)
    full=tuple(abs(l.qty) for l in legs)
    # Enumerate arbitrary residual quantities, including adverse hedge-loss
    # states. This is a sensitivity audit, not a closing sequence.
    rows=[];worst=None;full_worst=None;unbounded=0;above_initial=0;changed=0
    initial=expiry_bound(legs,full,state_cash(legs,full,s))
    if initial is None or initial<=0:raise ValueError("fixture not defined risk")
    for remaining in itertools.product(*(range(n+1) for n in full)):
        if not any(remaining):continue
        cash=state_cash(legs,remaining,s)
        bound=expiry_bound(legs,remaining,cash)
        if bound is None:unbounded+=1
        if bound is None or bound>initial+1e-9:changed+=1
        worst_state=min(mark_pnl(legs,remaining,cash,s,x) for x in SHOCKS)
        if remaining==full:full_worst=worst_state
        if worst_state < -initial-1e-9:above_initial+=1
        if worst is None or worst_state<worst:worst=worst_state
        rows.append(worst_state)
    return dict(asset=asset,strategy=name,nonflat_states=len(rows),scenario_evaluations=len(rows)*len(SHOCKS),
        unbounded_residual_expiry_states=unbounded,states_with_increased_or_unbounded_expiry_loss=changed,
        states_stressed_loss_exceeds_initial_expiry_loss=above_initial,
        full_bundle_expiry_loss_excluding_settlement_fees=initial,
        full_bundle_worst_stressed_pnl=full_worst,worst_residual_stressed_pnl=worst)

def run():
    rows=[audit(a,n) for a in ASSETS for n in RECIPES]
    return dict(mode="offline_synthetic_portfolio_stress",bundles=len(rows),strategies=len(RECIPES),
        shocks_per_state=len(SHOCKS),nonflat_states=sum(r["nonflat_states"] for r in rows),
        scenario_evaluations=sum(r["scenario_evaluations"] for r in rows),
        unbounded_residual_expiry_states=sum(r["unbounded_residual_expiry_states"] for r in rows),
        states_stressed_loss_exceeds_initial_expiry_loss=sum(r["states_stressed_loss_exceeds_initial_expiry_loss"] for r in rows),
        full_bundles_exceeding_expiry_loss=sum(r["full_bundle_worst_stressed_pnl"] < -r["full_bundle_expiry_loss_excluding_settlement_fees"]-1e-9 for r in rows),
        assumptions=dict(annual_iv=IV,days_to_expiry=3,fee_rate=FEE_RATE,baseline_spread=BASE_SPREAD,
            cash_basis="synthetic fills at baseline bid/ask",settlement_fees_in_expiry_bound=False),
        actual_multi_leg_margin_verified=False,actual_fills=False,profitability_verified=False,
        execution_enabled=False,results=rows)

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.report=run()
    def test_coverage(self):
        self.assertEqual(self.report["bundles"],16);self.assertEqual(self.report["shocks_per_state"],189)
    def test_counts(self):
        self.assertEqual(self.report["nonflat_states"],416)
        self.assertEqual(self.report["scenario_evaluations"],78624)
    def test_all_full_bounded(self):
        self.assertTrue(all(r["full_bundle_expiry_loss_excluding_settlement_fees"]>0 for r in self.report["results"]))
    def test_naked_residual_call(self):
        s,l=fixture("BTC","bear_call_credit");self.assertIsNone(expiry_bound(l,(2,0),state_cash(l,(2,0),s)))
    def test_long_only_residual(self):
        for r in self.report["results"]:
            if r["strategy"] in ("long_straddle","long_strangle"):self.assertEqual(r["unbounded_residual_expiry_states"],0)
    def test_spread(self):
        s,l=fixture("BTC","iron_condor");q=tuple(abs(x.qty) for x in l);c=state_cash(l,q,s)
        self.assertLess(mark_pnl(l,q,c,s,(1.,1.,.4,1.)),mark_pnl(l,q,c,s,(1.,1.,0.,1.)))
    def test_flat_cash_invariant(self):
        s,l=fixture("ETH","iron_condor");q=(0,)*len(l);c=state_cash(l,q,s)
        self.assertAlmostEqual(mark_pnl(l,q,c,s,SHOCKS[0]),c)
    def test_invalid_residual(self):
        s,l=fixture("BTC","long_straddle")
        with self.assertRaises(ValueError):state_cash(l,(3,0),s)
    def test_invalid_shock(self):
        s,l=fixture("BTC","long_straddle")
        with self.assertRaises(ValueError):quote(l[0],s,T,IV,-.1)
    def test_research_boundary(self):
        self.assertFalse(self.report["actual_fills"]);self.assertFalse(self.report["execution_enabled"])
        self.assertFalse(self.report["actual_multi_leg_margin_verified"])
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");p.add_argument("--run",action="store_true");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not a.run:p.error("offline synthetic audit only")
    print(json.dumps(run(),allow_nan=False))
