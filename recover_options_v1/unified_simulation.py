"""End-to-end synthetic integration harness, never a live trading process.

Exercise every supported strategy through probability evaluation, order previews,
synthetic receipts, durable restart, exit diagnostics and close reconciliation.
No account reads, exchange requests, strategy selection or actual order submission.
"""
import argparse, datetime, json, math, pathlib, tempfile, unittest
from strategies import Leg, candidates
import regime, volatility as vol, probability as prob
from execution_sim import Plan, Journal, fill
from bundle_preview import next_preview
from exit_orchestration import decide

NOW=1796550000
EXPIRY="071226"
ASSETS=("BTC","ETH")
STRATEGIES={"iron_condor","iron_butterfly","bull_put_credit","bear_call_credit",
            "bull_call_debit","bear_put_debit","long_straddle","long_strangle"}

def fixture(asset):
    if asset not in ASSETS:raise ValueError("unsupported fixture asset")
    # Explicitly artificial prices, not exchange observations.
    mult=.001 if asset=="BTC" else .01
    rows=[]
    for kind in ("C","P"):
        for strike in (90,94,97,100,103,106,110):
            premium=3 if strike==100 else 1.5 if strike in (97,103) else .5
            rows.append(dict(valid_quote=True,relative_spread=0.,spot=100.,
                contract_value=mult,underlying=asset,expiry_code=EXPIRY,strike=float(strike),
                option_type="call_options" if kind=="C" else "put_options",ask=float(premium),bid=float(premium)))
    end=NOW//3600*3600
    history=[(end-(720-i)*3600,100*math.exp(.002*math.sin(i*.19)+.003*math.cos(i*.031))) for i in range(720)]
    return rows,history

def market_fixture(plan,now,prices=None):
    products={};quotes={}
    for i,l in enumerate(plan.legs):
        sym=f"{l.kind}-{plan.asset}-{int(l.strike)}-{plan.expiry}"
        price=l.premium if prices is None else prices[i]
        products[sym]=dict(symbol=sym,id=i+1,contract_type="call_options" if l.kind=="C" else "put_options",
            state="live",trading_status="operational",contract_value=str(l.multiplier),tick_size=".1",
            settlement_time="2026-12-07T12:00:00Z")
        quotes[sym]=dict(valid_quote=True,bid=price,ask=price,received_at=now,quote_timestamp=now)
    return products,quotes

def replay(candidate,forecast,folder,close_prices=None):
    if candidate.get("execution_enabled") is not False or forecast.get("execution_enabled") is not False:
        raise ValueError("non-research input")
    if candidate["strategy"] not in STRATEGIES or candidate["asset"] not in ASSETS or forecast["strategy"]!=candidate["strategy"] or forecast["asset"]!=candidate["asset"] or forecast["expiry"]!=candidate["expiry"]:
        raise ValueError("research identity mismatch")
    plan=Plan(candidate["asset"],candidate["expiry"],tuple(Leg(**l) for l in candidate["legs"]))
    plan.validate()
    if any(l.qty not in (-1,1) for l in plan.legs):raise ValueError("fixture supports one bundle only")
    if candidate["expiry"]!=EXPIRY:raise ValueError("fixture expiry only")
    path=pathlib.Path(folder)/"simulation.sqlite"
    if path.exists():raise ValueError("fresh fixture journal required")
    j=Journal(path,plan)
    products,quotes=market_fixture(plan,NOW)
    fee=float(candidate["fee_reserve"])/(2*len(plan.legs))
    if not math.isfinite(fee) or fee<0:raise ValueError("invalid fee reserve")
    opening=[];closing=[]
    for i in range(len(plan.legs)):
        a=next_preview(plan,j.recover(),products,quotes,NOW,j.digest)
        if not a or a["transmission_enabled"] is not False or not a["synthetic"]:raise ValueError("unexpected preview")
        body=a["body"];opening.append(a["leg"])
        j.append(fill("entry-"+str(i),"open_fill",a["leg"],body["size"],float(body["limit_price"]),fee))
        j=Journal(path,plan)
    if j.recover()["phase"]!="active":raise ValueError("synthetic opening incomplete")
    # Near expiry triggers a deterministic close for every recipe. Prices are
    # explicit fixtures rather than simulated exchange market movements.
    close_time=int(datetime.datetime.fromisoformat("2026-12-07T11:30:00+00:00").timestamp())
    products,quotes=market_fixture(plan,close_time,close_prices)
    first=decide(j,products,quotes,close_time,fee*len(plan.legs),synthetic_metadata_verified=True)
    if first["action"]!="exit_preview":raise ValueError("expected exit preview")
    reasons=first["diagnostic"]["reasons"]
    for i in range(len(plan.legs)):
        a=decide(j,products,quotes,close_time,fee*len(plan.legs),synthetic_metadata_verified=True)
        if a["action"]!="exit_preview":raise ValueError("synthetic closing interrupted")
        p=a["preview"];body=p["body"]
        if body["reduce_only"] is not True or p["transmission_enabled"] is not False:raise ValueError("unsafe fixture preview")
        closing.append(p["leg"])
        j.append(fill("exit-"+str(i),"close_fill",p["leg"],body["size"],float(body["limit_price"]),fee))
        j=Journal(path,plan)
    state=j.recover()
    if state["phase"]!="closed" or any(state["remaining"]):raise ValueError("synthetic close incomplete")
    return dict(asset=plan.asset,strategy=candidate["strategy"],opening_legs=opening,closing_legs=closing,
        scenarios=len(forecast["scenarios"]),scenario_paths_per_model=100,
        forecast_calibrated=False,exit_reasons=reasons,restart_replay_verified=True,
        synthetic_closed=True,synthetic_net_cash=state["realized_pnl"],
        synthetic_fees=state["fees"],actual_fills=False,execution_enabled=False)

def run():
    results=[];contexts={}
    with tempfile.TemporaryDirectory() as d:
        for asset in ASSETS:
            rows,h=fixture(asset);contexts[asset]=regime.classify(h)["regime"]
            returns=regime.logreturns([p for t,p in h]);model=vol.fit_garch(returns)
            cs=list(candidates(rows,NOW))
            if {c["strategy"] for c in cs}!=STRATEGIES:raise ValueError("fixture coverage incomplete")
            for i,c in enumerate(cs):
                f=prob.evaluate(c,returns,model,NOW,100)
                folder=pathlib.Path(d)/f"{asset}-{i}";folder.mkdir()
                results.append(replay(c,f,folder))
    return dict(mode="synthetic_end_to_end",fixture_regimes=contexts,
        bundles=len(results),strategies=len({r["strategy"] for r in results}),
        assets=list(ASSETS),scenario_paths=sum(r["scenarios"]*r["scenario_paths_per_model"] for r in results),
        restart_replays=sum(r["restart_replay_verified"] for r in results),
        closed_bundles=sum(r["synthetic_closed"] for r in results),
        actual_fills=False,execution_enabled=False,profitability_verified=False,
        margin_verified=False,results=results)

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.result=run()
    def test_coverage(self):
        self.assertEqual(self.result["bundles"],16);self.assertEqual(self.result["strategies"],8)
    def test_closed(self):self.assertEqual(self.result["closed_bundles"],16)
    def test_restart(self):self.assertEqual(self.result["restart_replays"],16)
    def test_exit_reasons(self):
        self.assertTrue(all("near_expiry" in r["exit_reasons"] for r in self.result["results"]))
    def test_no_transmission(self):
        self.assertFalse(self.result["execution_enabled"]);self.assertFalse(self.result["actual_fills"])
    def test_costs(self):
        for r in self.result["results"]:
            self.assertAlmostEqual(r["synthetic_net_cash"],-r["synthetic_fees"])
    def test_scenarios(self):self.assertEqual(self.result["scenario_paths"],6400)
    def test_sequence(self):
        for asset in ASSETS:
            rows,_=fixture(asset)
            for c in candidates(rows,NOW):
                r=next(x for x in self.result["results"] if x["asset"]==asset and x["strategy"]==c["strategy"])
                longs={i for i,l in enumerate(c["legs"]) if l["qty"]>0}
                shorts=set(range(len(c["legs"])))-longs
                self.assertEqual(set(r["opening_legs"][:len(longs)]),longs)
                self.assertEqual(set(r["closing_legs"][:len(shorts)]),shorts)
    def test_invalid_asset(self):
        with self.assertRaises(ValueError):fixture("GOLD")

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");p.add_argument("--run",action="store_true");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not a.run:p.error("synthetic fixture only")
    out=run();out.pop("results");print(json.dumps(out,allow_nan=False))
