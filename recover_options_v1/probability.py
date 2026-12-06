"""Research-only scenario evaluation and hypothetical risk sizing.

Not a trading signal, order router, or calibrated probability estimate.
All probabilities are conditional on the specified simulation model.
"""
import argparse
import json
import math
import random
import statistics
import time
import unittest

import market_data as md
import volatility as vol
import regime
from strategies import Leg, candidates, metrics, payoff

PATHS=4000
SEED=271828

def terminal_prices(spot,hours,annual_vol,returns,paths=PATHS,seed=SEED,scale=1.,model="normal"):
    if not all(math.isfinite(x) and x>0 for x in (spot,hours,annual_vol,scale)) or not 2<=hours<=168:
        raise ValueError("invalid scenario parameters")
    if type(paths) is not int or not 100<=paths<=50000:raise ValueError("path count")
    rng=random.Random(seed)
    sigma=annual_vol*scale*math.sqrt(hours/vol.YEAR_HOURS)
    if model=="normal":
        shocks=(rng.gauss(0,1) for _ in range(paths))
    elif model=="bootstrap":
        if len(returns)<168 or not all(math.isfinite(x) for x in returns):raise ValueError("insufficient history")
        # Contiguous historical windows preserve within-window dependence.
        # Center and normalize horizon returns; tail shape remains empirical.
        n=math.ceil(hours)
        blocks=[sum(returns[i:i+n]) for i in range(len(returns)-n+1)]
        if len(blocks)<30:raise ValueError("insufficient horizon windows")
        avg=statistics.mean(blocks);sd=statistics.pstdev(blocks)
        if sd<=0:raise ValueError("degenerate history")
        z=[(x-avg)/sd for x in blocks]
        shocks=(rng.choice(z) for _ in range(paths))
    else:raise ValueError("unknown model")
    # Zero log drift is deliberate: no fitted directional return prediction.
    return [spot*math.exp(sigma*z) for z in shocks]

def stats(legs,cost,prices):
    if not prices or not all(math.isfinite(s) and s>=0 for s in prices):raise ValueError("invalid scenarios")
    m=metrics(legs,cost);p=sorted(payoff(legs,s,cost) for s in prices)
    n=len(p);tail=max(1,math.ceil(.05*n))
    ev=statistics.mean(p)
    return dict(probability_profit=sum(x>0 for x in p)/n,expected_pnl=ev,
        pnl_std=statistics.pstdev(p),pnl_5pct=p[tail-1],
        expected_shortfall_loss=max(0.,-statistics.mean(p[:tail])),
        expected_return_on_max_loss=ev/m["max_loss"] if m["max_loss"] is not None and m["max_loss"]>0 else None)

def evaluate(candidate,returns,model,now,paths=PATHS):
    legs=[Leg(**l) for l in candidate["legs"]]
    cost=candidate["fee_reserve"];spot=candidate["spot"]
    h=(vol.expiry(candidate["expiry"])-now)/3600
    sigma=vol.forecast(model,h)
    out={}
    for name,kind,scale in (("normal","normal",1.),("bootstrap","bootstrap",1.),
                             ("low_vol","normal",.75),("high_vol","normal",1.25)):
        out[name]=stats(legs,cost,terminal_prices(spot,h,sigma,returns,paths,scale=scale,model=kind))
    m=metrics(legs,cost)
    stress={str(p):payoff(legs,spot*(1+p),cost) for p in (-.40,-.20,-.10,0.,.10,.20,.40)}
    worst=min(x["expected_pnl"] for x in out.values())
    return dict(asset=candidate["asset"],strategy=candidate["strategy"],expiry=candidate["expiry"],
        maximum_loss=m["max_loss"],forecast_annual_vol=sigma,scenarios=out,
        stress_pnl=stress,worst_model_expected_pnl=worst,
        robust_positive=worst>0,rank_score=worst/m["max_loss"] if m["max_loss"] and not m["unlimited_loss"] else None,
        execution_enabled=False,calibrated=False)

def size_hypothetical(max_loss,equity,existing_reserved=0.,risk_fraction=.005,total_fraction=.02):
    """Illustrative cap on complete bundles using expiry loss, not broker margin.
    No actual account balance or executable order quantities are returned.
    """
    vals=(max_loss,equity,existing_reserved,risk_fraction,total_fraction)
    if not all(isinstance(x,(int,float)) and math.isfinite(x) for x in vals) or max_loss<=0 or equity<=0 or existing_reserved<0 or not 0<risk_fraction<=total_fraction<=1:
        raise ValueError("invalid hypothetical budget")
    budget=max(0.,min(equity*risk_fraction,equity*total_fraction-existing_reserved))
    return dict(hypothetical_bundles=math.floor(budget/max_loss),risk_budget=budget,
        account_verified=False,margin_verified=False,execution_enabled=False)

class Tests(unittest.TestCase):
    def test_reproducible(self):
        a=terminal_prices(100,24,.5,[],100);self.assertEqual(a,terminal_prices(100,24,.5,[],100))
    def test_bootstrap(self):
        r=[.01*math.sin(i*.71)+.004*math.cos(i*.13) for i in range(720)]
        self.assertEqual(len(terminal_prices(100,24,.5,r,100,model="bootstrap")),100)
    def test_degenerate_history(self):
        with self.assertRaises(ValueError):terminal_prices(100,24,.5,[.01,-.02,.005,.003]*180,100,model="bootstrap")
    def test_short_history(self):
        with self.assertRaises(ValueError):terminal_prices(100,24,.5,[.01],100,model="bootstrap")
    def test_pnl(self):
        s=stats([Leg("C",100,1,5)],0,[90,100,110,120])
        self.assertEqual(s["probability_profit"],.5);self.assertEqual(s["expected_pnl"],2.5);self.assertEqual(s["expected_shortfall_loss"],5)
    def test_cost(self):
        self.assertEqual(stats([Leg("C",100,1,5)],2,[100])["expected_pnl"],-7)
    def test_size(self):
        self.assertEqual(size_hypothetical(5,10000)["hypothetical_bundles"],10)
    def test_portfolio_cap(self):
        self.assertEqual(size_hypothetical(5,10000,195)["hypothetical_bundles"],1)
        self.assertEqual(size_hypothetical(5,10000,200)["hypothetical_bundles"],0)
    def test_invalid_size(self):
        with self.assertRaises(ValueError):size_hypothetical(0,10000)
    def test_stress(self):
        ls=[Leg("P",80,1,1),Leg("P",90,-1,3),Leg("C",110,-1,3),Leg("C",120,1,1)]
        self.assertEqual(payoff(ls,50,1),-7);self.assertEqual(payoff(ls,150,1),-7)
    def test_invalid_paths(self):
        with self.assertRaises(ValueError):terminal_prices(100,24,.5,[],0)
    def test_eval(self):
        now=vol.expiry("081226")-24*3600
        r=[.01*math.sin(i*.71)+.004*math.cos(i*.13) for i in range(720)]
        c=dict(asset="BTC",strategy="long_straddle",expiry="081226",spot=100,fee_reserve=1,
               legs=[dict(kind=k,strike=100,qty=1,premium=5,multiplier=1) for k in ("C","P")])
        out=evaluate(c,r,vol.fit_garch(r),now,100)
        self.assertEqual(len(out["scenarios"]),4);self.assertEqual(out["maximum_loss"],11)
        self.assertFalse(out["execution_enabled"])

def main():
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    now=int(time.time());end=now//3600*3600
    hist={};errors={}
    for asset in ("BTC","ETH"):
        try:
            r=regime.logreturns([x[1] for x in regime.spot(asset,end)])
            hist[asset]=(r,vol.fit_garch(r))
        except Exception as e:errors[asset]=str(e)[:150]
    rows=md.normalize(md.fetch(),int(time.time()))
    cs=list(candidates(rows,now));results=[]
    for c in cs:
        if c["asset"] not in hist:continue
        try:results.append(evaluate(c,*hist[c["asset"]],now))
        except ValueError as e:errors[c["asset"]+"_"+c["strategy"]+"_"+c["expiry"]]=str(e)[:150]
    robust=[r for r in results if r["robust_positive"] and r["rank_score"] is not None]
    # Diagnostics only: do not publish actionable candidate ranking or quantities.
    print(json.dumps(dict(candidates=len(cs),evaluated=len(results),robust_positive=len(robust),
        by_asset={a:dict(evaluated=sum(r["asset"]==a for r in results),
            robust_positive=sum(r["asset"]==a for r in robust)) for a in ("BTC","ETH")},
        scenario_evaluations=4*PATHS*len(results),history={a:len(v[0]) for a,v in hist.items()},
        errors=errors,quote_units_verified=False,calibrated=False,execution_enabled=False),allow_nan=False))
if __name__=="__main__":main()
