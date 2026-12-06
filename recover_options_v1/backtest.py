"""Chronological, expiry-only options replay. No broker or account access.

Input JSONL rows must contain contemporaneous normalized option snapshots and
separately observed final settlement index. Trade candles are not bid/ask data.
Synthetic fixtures are never reported as historical exchange performance.
"""
import argparse
import collections
import datetime as dt
import json
import math
import statistics
import unittest

import strategies as st
import volatility as vol

MAX_LINES=20000
MAX_LINE=8*1024*1024

def read_jsonl(path):
    with open(path,encoding="utf-8") as f:
        for i,line in enumerate(f,1):
            if i>MAX_LINES or len(line)>MAX_LINE:raise ValueError("input exceeds research bounds")
            if line.strip():yield json.loads(line)

def episodes(records,mode):
    seen=set()
    for rec in records:
        if rec.get("source_kind")!=mode:raise ValueError("mixed or unidentified provenance")
        if mode=="archived_quotes" and (rec.get("quote_units_verified") is not True or rec.get("settlement_verified") is not True):
            raise ValueError("archived data requires verified units and settlement")
        now=rec["observed_at"];settle=rec["settlement_at"];spot=rec["settlement_index"]
        if not isinstance(now,int) or not isinstance(settle,int) or not now<settle or not math.isfinite(spot) or spot<=0:raise ValueError("invalid observation or settlement")
        if rec["asset"] not in ("BTC","ETH"):raise ValueError("unsupported asset")
        if rec["settlement_observed_at"]<settle:raise ValueError("settlement not yet observable")
        key=(rec["asset"],now,settle)
        if key in seen:raise ValueError("duplicate snapshot")
        seen.add(key)
        rows=rec["quotes"]
        for r in rows:
            if r["underlying"]!=rec["asset"] or vol.expiry(r["expiry_code"])!=settle:raise ValueError("mixed asset or expiry")
            if r["received_at"]>now or now-r["received_at"]>60:raise ValueError("lookahead or stale quote")
            if mode=="archived_quotes" and r.get("quote_time_verified") is not True:raise ValueError("unverified quote timestamp")
        # Selection receives only point-in-time quotes, never settlement information.
        for c in st.candidates(rows,now):
            ls=[st.Leg(**l) for l in c["legs"]]
            if c["max_loss"] is None or c["max_loss"]<=0:continue
            yield dict(asset=c["asset"],strategy=c["strategy"],entry=now,exit=settle,
                       pnl=st.payoff(ls,spot,c["fee_reserve"]),gross=st.payoff(ls,spot,0),
                       reserve=c["fee_reserve"],risk=c["max_loss"])

def chronological(trades,start,end):
    # Each strategy/asset is an independent sleeve; overlapping positions within
    # that sleeve are skipped. Boundary-crossing episodes are excluded.
    last={};out=[]
    for t in sorted(trades,key=lambda x:(x["entry"],x["exit"],x["asset"],x["strategy"])):
        if not start<=t["entry"]<t["exit"]<=end:continue
        key=t["asset"],t["strategy"]
        if t["entry"]<last.get(key,start):continue
        out.append(t);last[key]=t["exit"]
    return out

def metrics(trades,fee_multiplier=1.):
    p=[t["gross"]-t["reserve"]*fee_multiplier for t in trades]
    if not p:return dict(trades=0)
    wins=sum(x for x in p if x>0);loss=-sum(x for x in p if x<0)
    total=peak=drawdown=0.
    for x in p:
        total+=x;peak=max(peak,total);drawdown=max(drawdown,peak-total)
    risk=sum(t["risk"]+(fee_multiplier-1)*t["reserve"] for t in trades)
    return dict(trades=len(p),net_pnl=total,win_rate=sum(x>0 for x in p)/len(p),
                profit_factor=wins/loss if loss>0 else None,
                max_closed_trade_drawdown=drawdown,mean_pnl=statistics.mean(p),
                pnl_per_total_risk=total/risk if risk>0 else None,
                annualized_sharpe=None,mark_to_market_drawdown=None)

def report(records,split,mode):
    if mode not in ("synthetic","archived_quotes"):raise ValueError("invalid provenance")
    ts=list(episodes(records,mode))
    out={}
    for name,start,end in (("development",0,split),("holdout",split,2**62)):
        groups=collections.defaultdict(list)
        for t in chronological(ts,start,end):groups[(t["asset"],t["strategy"])].append(t)
        out[name]={a+":"+s:{str(k):metrics(v,k) for k in (1.,1.5,2.)} for (a,s),v in groups.items()}
    return dict(source_kind=mode,split=split,raw_candidates=len(ts),results=out,
                historical_profitability_verified=False,execution_enabled=False,
                limitations=["fixed strike recipes","expiry-only","assumed simultaneous bid/ask fills",
                             "estimated fees","no order depth or intraday margin simulation",
                             "no annualized Sharpe without regular equity series"])

class Tests(unittest.TestCase):
    def fixture(self,now=None,price=100):
        settle=int(vol.expiry("081226"));now=settle-86400 if now is None else now
        rows=[]
        for k in (94,97,100,103,106):
            for call in (True,False):
                mid=vol.price(100,k,(settle-now)/3600/vol.YEAR_HOURS,.8,call)
                if mid<=0:continue
                rows.append(dict(underlying="BTC",expiry_code="081226",option_type="call_options" if call else "put_options",
                    strike=k,spot=100,contract_value=1,valid_quote=True,relative_spread=.02,
                    bid=mid*.99,ask=mid*1.01,received_at=now))
        return dict(source_kind="synthetic",asset="BTC",observed_at=now,settlement_at=settle,
                    settlement_index=price,settlement_observed_at=settle,quotes=rows)
    def test_candidates(self):self.assertGreater(len(list(episodes([self.fixture()],"synthetic"))),0)
    def test_lookahead(self):
        r=self.fixture();r["quotes"][0]["received_at"]+=1
        with self.assertRaises(ValueError):list(episodes([r],"synthetic"))
    def test_stale(self):
        r=self.fixture();r["quotes"][0]["received_at"]-=61
        with self.assertRaises(ValueError):list(episodes([r],"synthetic"))
    def test_provenance(self):
        with self.assertRaises(ValueError):list(episodes([self.fixture()],"archived_quotes"))
    def test_settlement_time(self):
        r=self.fixture();r["settlement_observed_at"]-=1
        with self.assertRaises(ValueError):list(episodes([r],"synthetic"))
    def test_duplicate(self):
        r=self.fixture()
        with self.assertRaises(ValueError):list(episodes([r,r],"synthetic"))
    def test_split(self):
        r=self.fixture();x=report([r],r["observed_at"]+1,"synthetic")
        self.assertEqual(x["results"],{"development":{},"holdout":{}})
    def test_overlap(self):
        r=self.fixture();r2=self.fixture(r["observed_at"]+60)
        ts=list(episodes([r,r2],"synthetic"));out=chronological(ts,0,2**62)
        self.assertEqual(len(out),len({(t["asset"],t["strategy"]) for t in out}))
    def test_fees(self):
        t=[dict(gross=4,reserve=1,risk=5)]
        self.assertEqual(metrics(t,2)["net_pnl"],2)
    def test_drawdown(self):
        t=[dict(gross=x,reserve=0,risk=10) for x in (5,-2,-4,3)]
        self.assertEqual(metrics(t)["max_closed_trade_drawdown"],6)
    def test_no_future_selection(self):
        a=list(episodes([self.fixture(price=80)],"synthetic"))
        b=list(episodes([self.fixture(price=120)],"synthetic"))
        self.assertEqual([(x["strategy"],x["risk"],x["reserve"]) for x in a],[(x["strategy"],x["risk"],x["reserve"]) for x in b])

def main():
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true")
    p.add_argument("--input");p.add_argument("--split",type=int);p.add_argument("--mode",choices=["synthetic","archived_quotes"])
    a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not a.input or a.split is None or not a.mode:p.error("input, split and explicit provenance mode required")
    print(json.dumps(report(read_jsonl(a.input),a.split,a.mode),allow_nan=False))
if __name__=="__main__":main()
