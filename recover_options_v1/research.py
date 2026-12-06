"""Unified public-market research pipeline, deliberately non-executing."""
import argparse, collections, json, math, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
import scanner, regime, volatility as vol, strategies as st, probability as prob, quote_quality as qq

def research(rows, histories, now, paths=1000):
    if type(paths) is not int or not 100<=paths<=4000:raise ValueError("path budget")
    if not rows or len(rows)>5000:raise ValueError("chain bounds")
    if any(r.get("received_at")!=now for r in rows):raise ValueError("mixed snapshot")
    good=[r for r in rows if qq.classify(r)=="research_eligible"]
    models={}; market={}; errors={}
    for asset,seq in histories.items():
        if asset not in ("BTC","ETH"):continue
        try:
            seq=list(seq)
            if len(seq)<169 or any(t>=now//3600*3600 for t,p in seq):raise ValueError("incomplete or future history")
            if any(b[0]-a[0]!=3600 for a,b in zip(seq,seq[1:])):raise ValueError("history gap")
            prices=[p for t,p in seq]
            if not all(math.isfinite(p) and p>0 for p in prices):raise ValueError("invalid history")
            r=regime.logreturns(prices)
            m=vol.fit_garch(r);models[asset]=(r,m)
            market[asset]=regime.classify(seq)
        except (ValueError,ArithmeticError) as e:errors[asset]=str(e)[:150]
    surface=vol.surface(good,{a:m for a,(r,m) in models.items()},now)
    cs=list(st.candidates(good,now))
    results=[];failed=collections.Counter()
    for c in cs:
        if c["asset"] not in models:failed["missing_history"]+=1;continue
        try:results.append(prob.evaluate(c,*models[c["asset"]],now,paths))
        except (ValueError,ArithmeticError) as e:failed[type(e).__name__]+=1
    counts={}
    for asset in ("BTC","ETH"):
        rs=[r for r in results if r["asset"]==asset]
        counts[asset]=dict(evaluated=len(rs),robust_positive=sum(r["robust_positive"] for r in rs))
    return dict(mode="unified_public_research",observed_at=now,contracts=len(rows),eligible_quotes=len(good),
        candidates=len(cs),evaluated=len(results),scenario_evaluations=len(results)*paths*4,
        by_asset=counts,market=market,volatility_expiry_groups=len(surface),errors=errors,
        evaluation_failures=dict(failed),execution_enabled=False,account_verified=False,
        quote_units_verified=False,depth_verified=False,profitability_verified=False,
        calibrated=False,selection_policy="diagnostic_only",source="production_public")

def run(paths=1000):
    end=int(time.time())//3600*3600
    histories={};fetch_errors={}
    for asset in ("BTC","ETH"):
        try:histories[asset]=regime.spot(asset,end)
        except Exception as e:fetch_errors[asset]=type(e).__name__
    rows=scanner.public_rows(scanner.PROD)
    now=rows[0]["received_at"]
    out=research(rows,histories,now,paths)
    out["history_fetch_errors"]=fetch_errors
    out["completed_at"]=int(time.time())
    return out

class Tests(unittest.TestCase):
    def sample(self):
        t=1796555000
        r=dict(received_at=t,exchange_timestamp=(t-2)*10**6,bid=1.,ask=1.1,
               underlying="BTC",expiry_code="081226",option_type="call_options",
               strike=100.,spot=100.,contract_value=.001,valid_quote=True,
               relative_spread=.095,delta=.5)
        end=t//3600*3600
        seq=[(end-(720-i)*3600,100+math.sin(i*.31)+math.cos(i*.17)) for i in range(720)]
        return [r],{"BTC":seq},t
    def test_integrate(self):
        rows,h,t=self.sample()
        with patch("volatility.surface",return_value=[]),patch("strategies.candidates",return_value=[]):
            r=research(rows,h,t,100)
        self.assertEqual(r["eligible_quotes"],1);self.assertIn("BTC",r["market"])
        self.assertFalse(r["execution_enabled"])
    def test_mixed(self):
        rows,h,t=self.sample();rows[0]["received_at"]-=1
        with self.assertRaises(ValueError):research(rows,h,t,100)
    def test_gap(self):
        rows,h,t=self.sample();h["BTC"].pop(100)
        with patch("volatility.surface",return_value=[]),patch("strategies.candidates",return_value=[]):
            r=research(rows,h,t,100)
        self.assertIn("BTC",r["errors"])
    def test_missing_history(self):
        rows,h,t=self.sample()
        with patch("volatility.surface",return_value=[]),patch("strategies.candidates",return_value=[{"asset":"BTC"}]):
            r=research(rows,{},t,100)
        self.assertEqual(r["evaluation_failures"]["missing_history"],1)
    def test_evaluation(self):
        rows,h,t=self.sample()
        with patch("volatility.surface",return_value=[]),patch("strategies.candidates",return_value=[{"asset":"BTC"}]),patch("probability.evaluate",return_value={"asset":"BTC","robust_positive":True}):
            r=research(rows,h,t,100)
        self.assertEqual(r["scenario_evaluations"],400)
        self.assertEqual(r["by_asset"]["BTC"]["robust_positive"],1)
        self.assertFalse(r["profitability_verified"])
    def test_paths(self):
        rows,h,t=self.sample()
        with self.assertRaises(ValueError):research(rows,h,t,5000)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true")
    p.add_argument("--paths",type=int,default=1000);p.add_argument("--status")
    a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    r=run(a.paths)
    if a.status:scanner.save_status(Path(a.status),r)
    print(json.dumps(r,allow_nan=False))
