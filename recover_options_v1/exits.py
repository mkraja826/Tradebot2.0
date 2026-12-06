"""Offline bundle-level options exit diagnostics.

No account reads, order creation, execution or automated trading. Thresholds
are uncalibrated research defaults. Inputs must be normalized to USD per
underlying unit and use explicitly verified quote timestamps.
"""
import dataclasses
import math
import unittest
import argparse
import json
from strategies import Leg, metrics

@dataclasses.dataclass(frozen=True)
class Policy:
    stop_fraction:float=.50
    profit_fraction:float=.60
    trail_activation:float=.30
    trail_giveback:float=.20
    near_expiry_seconds:int=3600
    quote_age_seconds:int=30

@dataclasses.dataclass(frozen=True)
class Quote:
    kind:str
    strike:float
    bid:float
    ask:float
    timestamp:int
    delta:float|None=None
    gamma:float|None=None
    theta:float|None=None
    vega:float|None=None

def finite(x):return isinstance(x,(float,int)) and math.isfinite(x)

def evaluate(legs,quotes,now,expiry,entry_fee,exit_fee_reserve,previous_peak,
             policy=Policy(),units_verified=False,timestamps_verified=False):
    """Return a research label, not an executable instruction."""
    result=dict(execution_enabled=False,calibrated=False,action="unavailable")
    if not units_verified or not timestamps_verified:
        return dict(result,reason="unverified_quote_metadata")
    if not all(finite(x) for x in (now,expiry,entry_fee,exit_fee_reserve,previous_peak)) or min(entry_fee,exit_fee_reserve)<0:
        raise ValueError("invalid position inputs")
    if not all(0<x<=1 for x in (policy.stop_fraction,policy.profit_fraction,policy.trail_activation,policy.trail_giveback)) or min(policy.quote_age_seconds,policy.near_expiry_seconds)<0:
        raise ValueError("invalid research policy")
    if expiry<=now:return dict(result,reason="settlement_reconciliation_required")
    m=metrics(legs,entry_fee+exit_fee_reserve)
    if m["unlimited_loss"] or not m["max_loss"]:return dict(result,reason="unsupported_risk_structure")
    if len({(l.kind,l.strike) for l in legs})!=len(legs):raise ValueError("duplicate position leg")
    # Quotes are provided for exactly one asset and expiry by the caller.
    by_key={(q.kind,q.strike):q for q in quotes}
    if len(by_key)!=len(quotes):raise ValueError("duplicate quote")
    if set(by_key)!={(l.kind,l.strike) for l in legs}:
        return dict(result,reason="incomplete_bundle_quotes")
    pnl=-entry_fee-exit_fee_reserve
    greeks={k:0. for k in ("delta","gamma","theta","vega")}
    missing=set()
    for l in legs:
        q=by_key[(l.kind,l.strike)]
        if not all(finite(x) for x in (q.bid,q.ask,q.timestamp)) or not 0<q.bid<=q.ask or not 0<=now-q.timestamp<=policy.quote_age_seconds:
            return dict(result,reason="stale_or_invalid_bundle_quote")
        # Close a long at bid, close a short at ask.
        close=q.bid if l.qty>0 else q.ask
        pnl+=l.qty*l.multiplier*(close-l.premium)
        for k in greeks:
            g=getattr(q,k)
            if not finite(g):missing.add(k)
            else:greeks[k]+=l.qty*l.multiplier*g
    for k in missing:greeks[k]=None
    peak=max(0.,previous_peak,pnl)
    risk=m["max_loss"]
    profit_target=(m["max_profit"]*policy.profit_fraction
                   if m["max_profit"] is not None and m["max_profit"]>0
                   else risk*policy.profit_fraction)
    reasons=[]
    if pnl<=-risk*policy.stop_fraction:reasons.append("loss_threshold")
    if expiry-now<=policy.near_expiry_seconds:reasons.append("near_expiry")
    if pnl>=profit_target:reasons.append("profit_threshold")
    if peak>=risk*policy.trail_activation and peak-pnl>=risk*policy.trail_giveback:
        reasons.append("profit_giveback")
    return dict(result,action="review_bundle_exit" if reasons else "monitor",
                reasons=reasons,estimated_net_close_pnl=pnl,peak_pnl=peak,
                expiry_max_loss=risk,profit_target=profit_target,
                portfolio_greeks=greeks,greek_units_verified=units_verified,
                seconds_to_expiry=expiry-now,whole_bundle_only=True,
                actual_fill_or_margin_verified=False)

def recovery_summary(closed):
    """Descriptive loss accounting only, never increases risk or sizes trades."""
    seen=set(); cumulative=0.;high=0.;drawdown=0.;streak=0
    for record in closed:
        key=record["id"];pnl=record["net_pnl"]
        if key in seen or not finite(pnl) or record.get("reconciled") is not True:
            raise ValueError("duplicate or unreconciled outcome")
        seen.add(key)
        cumulative+=pnl;high=max(high,cumulative)
        drawdown=max(drawdown,high-cumulative)
        streak=streak+1 if pnl<0 else 0
    return dict(closed_count=len(seen),net_pnl=cumulative,
                deficit_from_high_water=high-cumulative,max_closed_drawdown=drawdown,
                consecutive_losses=streak,risk_escalation=False,
                recovery_profit_guaranteed=False,execution_enabled=False)

class Tests(unittest.TestCase):
    def legs(self):return [Leg("C",100,1,5),Leg("C",110,-1,2)]
    def run_case(self,bid=5,ask=2,now=1000,expiry=10000,peak=0,**kw):
        qs=[Quote("C",100,bid,bid+.1,now,.6,.02,-.1,.3),
            Quote("C",110,max(.01,ask-.1),ask,now,.3,.01,-.05,.2)]
        opts=dict(units_verified=True,timestamps_verified=True);opts.update(kw)
        return evaluate(self.legs(),qs,now,expiry,.1,.1,peak,**opts)
    def test_monitor(self):self.assertEqual(self.run_case()["action"],"monitor")
    def test_loss(self):self.assertIn("loss_threshold",self.run_case(bid=2,ask=1)["reasons"])
    def test_profit(self):self.assertIn("profit_threshold",self.run_case(bid=9,ask=1)["reasons"])
    def test_trail(self):self.assertIn("profit_giveback",self.run_case(bid=6,ask=2,peak=3)["reasons"])
    def test_expiry(self):self.assertIn("near_expiry",self.run_case(expiry=3000)["reasons"])
    def test_settled(self):self.assertEqual(self.run_case(expiry=1000)["reason"],"settlement_reconciliation_required")
    def test_unverified(self):self.assertEqual(self.run_case(units_verified=False)["reason"],"unverified_quote_metadata")
    def test_greeks(self):self.assertAlmostEqual(self.run_case()["portfolio_greeks"]["delta"],.3)
    def test_incomplete(self):
        r=evaluate(self.legs(),[],1000,10000,0,0,0,units_verified=True,timestamps_verified=True)
        self.assertEqual(r["reason"],"incomplete_bundle_quotes")
    def test_stale(self):
        q=[Quote("C",100,5,6,900),Quote("C",110,1,2,1000)]
        r=evaluate(self.legs(),q,1000,10000,0,0,0,units_verified=True,timestamps_verified=True)
        self.assertEqual(r["reason"],"stale_or_invalid_bundle_quote")
    def test_net(self):self.assertAlmostEqual(self.run_case()["estimated_net_close_pnl"],-.2)
    def test_recovery(self):
        r=recovery_summary([dict(id=i,net_pnl=p,reconciled=True) for i,p in enumerate([5,-3,-2])])
        self.assertEqual((r["deficit_from_high_water"],r["consecutive_losses"],r["risk_escalation"]),(5,2,False))
    def test_unreconciled(self):
        with self.assertRaises(ValueError):recovery_summary([dict(id=1,net_pnl=5,reconciled=False)])
    def test_duplicate(self):
        x=dict(id=1,net_pnl=5,reconciled=True)
        with self.assertRaises(ValueError):recovery_summary([x,x])

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    p.error("offline library; use --self-test")
