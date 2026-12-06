"""Read-only performance evidence from the prospective options journal.

Hypothetical expiry outcomes only. No orders, account access, rankings or
automated strategy updates. Overlapping observations are not portfolio trades.
"""
import argparse
import collections
import json
import math
import os
import pathlib
import sqlite3
import statistics
import tempfile
import time
import unittest

MODELS=("normal","bootstrap","low_vol","high_vol")
STRATEGIES=("iron_condor","bull_put_credit","bear_call_credit","bull_call_debit","bear_put_debit","long_straddle","long_strangle","iron_butterfly")
MAX_ROWS=20000
MIN_CLUSTERS=30

def finite(x):
    return type(x) in (int,float) and math.isfinite(x)

def validated(row):
    ident,observed,expiry,payload,outcome=row
    p=json.loads(payload)
    if p.get("asset") not in ("BTC","ETH") or p.get("strategy") not in STRATEGIES:
        raise ValueError("unknown research identity")
    if type(observed) is not int or type(expiry) is not int or observed>=expiry or p.get("observed_at")!=observed:
        raise ValueError("invalid journal time")
    if p.get("fill_verified") is not False or p.get("fee_verified") is not False:
        raise ValueError("unexpected provenance")
    if not finite(p.get("max_loss")) or p["max_loss"]<=0:raise ValueError("invalid risk")
    probs=p["probabilities"]
    if any(not finite(probs.get(k)) or not 0<=probs[k]<=1 for k in MODELS):
        raise ValueError("invalid probability")
    o=json.loads(outcome) if outcome is not None else None
    if o is not None:
        pnl=o.get("hypothetical_expiry_pnl")
        if not finite(pnl) or type(o.get("profitable")) is not bool or o["profitable"]!=(pnl>0) or o.get("actual_fill_verified") is not False:
            raise ValueError("invalid outcome")
        if type(o.get("reconciled_at")) is not int or o["reconciled_at"]<expiry:
            raise ValueError("premature settlement")
    return dict(id=ident,observed=observed,expiry=expiry,p=p,o=o)

def metrics(rows,now):
    closed=[r for r in rows if r["o"] is not None]
    pnls=[r["o"]["hypothetical_expiry_pnl"] for r in closed]
    clusters=collections.defaultdict(list)
    for r in closed:clusters[(r["p"]["asset"],r["expiry"])].append(r)
    n=len(closed)
    wins=sum(x>0 for x in pnls)
    losses=sum(x<0 for x in pnls)
    gross_profit=sum(x for x in pnls if x>0)
    gross_loss=-sum(x for x in pnls if x<0)
    def brier(rs,k):
        return statistics.mean((r["p"]["probabilities"][k]-int(r["o"]["profitable"]))**2 for r in rs)
    return dict(observations=len(rows),settled=n,pending=len(rows)-n,
        overdue=sum(r["o"] is None and r["expiry"]+7200<now for r in rows),
        distinct_asset_expiries=len(clusters),wins=wins,losses=losses,breakeven=n-wins-losses,
        hypothetical_win_rate=wins/n if n else None,
        mean_hypothetical_pnl=statistics.mean(pnls) if n else None,
        sum_hypothetical_pnl=sum(pnls) if n else None,
        mean_return_on_max_loss=statistics.mean(r["o"]["hypothetical_expiry_pnl"]/r["p"]["max_loss"] for r in closed) if n else None,
        profit_factor=gross_profit/gross_loss if gross_loss>0 else None,
        profit_factor_status="available" if gross_loss>0 else ("no_losses_observed" if n else "no_settled_observations"),
        brier={k:brier(closed,k) if n else None for k in MODELS},
        cluster_weighted_brier={k:statistics.mean(brier(rs,k) for rs in clusters.values()) if clusters else None for k in MODELS},
        evidence_status="insufficient_expiry_clusters" if len(clusters)<MIN_CLUSTERS else "descriptive_review_only",
        actual_profitability_verified=False)

def report(path,now=None):
    now=int(time.time()) if now is None else now
    path=pathlib.Path(path)
    with sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=5) as c:
        c.execute("PRAGMA query_only=ON")
        raw=c.execute("SELECT id,observed,expiry,payload,outcome FROM observations ORDER BY observed,id LIMIT ?",(MAX_ROWS+1,)).fetchall()
    if len(raw)>MAX_ROWS:raise ValueError("journal capacity")
    rows=[validated(r) for r in raw]
    if any(r["observed"]>now or (r["o"] is not None and r["o"]["reconciled_at"]>now) for r in rows):
        raise ValueError("future observation")
    return dict(schema=1,mode="hypothetical_expiry_research",generated_at=now,
        overall=metrics(rows,now),
        by_strategy={s:metrics([r for r in rows if r["p"]["strategy"]==s],now) for s in STRATEGIES},
        by_asset={a:metrics([r for r in rows if r["p"]["asset"]==a],now) for a in ("BTC","ETH")},
        by_asset_strategy={a:{s:metrics([r for r in rows if r["p"]["asset"]==a and r["p"]["strategy"]==s],now) for s in STRATEGIES} for a in ("BTC","ETH")},
        minimum_review_clusters=MIN_CLUSTERS,calibrated=False,execution_enabled=False,
        actual_profitability_verified=False,portfolio_drawdown=None,sharpe=None,
        market_regime_at_entry_available=False,
        limitations=["overlapping observations are not independent trades","estimated fees and quote fills are not verified","expiry-only outcomes omit intraday path and margin","market regime not recorded in source journal"])

def publish(path,doc):
    path=pathlib.Path(path)
    data=json.dumps(doc,allow_nan=False,sort_keys=True,separators=(",",":")).encode()
    if len(data)>256*1024:raise ValueError("report size")
    with tempfile.NamedTemporaryFile(dir=path.parent,prefix=".report-",delete=False) as f:
        try:
            f.write(data);f.flush();os.fsync(f.fileno());os.chmod(f.name,0o600);os.replace(f.name,path)
        finally:
            if os.path.exists(f.name):os.unlink(f.name)

class Tests(unittest.TestCase):
    def row(self,pnl=None,expiry=2000,asset="BTC",id="a"):
        p=dict(asset=asset,strategy="iron_condor",observed_at=1000,fill_verified=False,fee_verified=False,max_loss=10.,probabilities={k:.6 for k in MODELS})
        o=None if pnl is None else dict(hypothetical_expiry_pnl=pnl,profitable=pnl>0,actual_fill_verified=False,reconciled_at=expiry+1)
        return validated((id,1000,expiry,json.dumps(p),None if o is None else json.dumps(o)))
    def test_pending(self):
        m=metrics([self.row()],1500);self.assertEqual(m["pending"],1);self.assertIsNone(m["profit_factor"]);self.assertIsNone(m["hypothetical_win_rate"])
    def test_returns(self):
        m=metrics([self.row(4),self.row(-2,id="b"),self.row(0,id="c")],3000)
        self.assertEqual(m["profit_factor"],2);self.assertEqual(m["breakeven"],1);self.assertAlmostEqual(m["mean_return_on_max_loss"],.2/3)
    def test_no_losses(self):
        m=metrics([self.row(3)],3000);self.assertIsNone(m["profit_factor"]);self.assertEqual(m["profit_factor_status"],"no_losses_observed")
    def test_clusters(self):
        m=metrics([self.row(4),self.row(4,id="b"),self.row(-2,expiry=2100,id="c")],3000)
        self.assertEqual(m["distinct_asset_expiries"],2);self.assertAlmostEqual(m["cluster_weighted_brier"]["normal"],.26)
    def test_overdue(self):
        self.assertEqual(metrics([self.row()],10000)["overdue"],1)
    def test_provenance(self):
        p=self.row()["p"];p["fill_verified"]=True
        with self.assertRaises(ValueError):validated(("x",1000,2000,json.dumps(p),None))
    def test_report(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"journal"
            with sqlite3.connect(p) as c:
                c.execute("CREATE TABLE observations(id TEXT, observed INTEGER, expiry INTEGER,payload TEXT,outcome TEXT)")
                r=self.row();c.execute("INSERT INTO observations VALUES(?,?,?,?,NULL)",(r["id"],r["observed"],r["expiry"],json.dumps(r["p"])))
            out=report(p,3000);self.assertEqual(out["by_strategy"]["iron_condor"]["pending"],1);self.assertEqual(len(out["by_strategy"]),8)
            self.assertIsNone(out["sharpe"]);publish(pathlib.Path(d)/"report.json",out)
            self.assertFalse(json.loads((pathlib.Path(d)/"report.json").read_text())["execution_enabled"])

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");p.add_argument("--db");p.add_argument("--output");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not a.db:p.error("journal required")
    doc=report(a.db)
    if a.output:publish(a.output,doc)
    print(json.dumps(dict(overall=doc["overall"],by_strategy={k:{x:v[x] for x in ("observations","settled","pending","overdue","profit_factor","hypothetical_win_rate")} for k,v in doc["by_strategy"].items()},execution_enabled=False),allow_nan=False))
