"""Regime and horizon diagnostics for prospectively recorded research.
Unknown legacy context stays unknown. No model ranking or trading actions.
"""
import argparse, collections, json, pathlib, sqlite3, time, unittest
import performance as perf

REGIMES=("breakout_up","breakout_down","reversal_candidate","volatile","trend_up","trend_down","compression","range","uncertain","unknown")
HORIZONS=("2h_to_24h","24h_to_72h","72h_to_168h","unknown")

def labels(r):
    hours=(r["expiry"]-r["observed"])/3600
    horizon="2h_to_24h" if 2<=hours<=24 else "24h_to_72h" if 24<hours<=72 else "72h_to_168h" if 72<hours<=168 else "unknown"
    ctx=r["p"].get("market_context")
    if ctx is None:return "unknown",horizon
    if not isinstance(ctx,dict) or ctx.get("regime") not in REGIMES[:-1] or ctx.get("history_source")!="coinbase_spot_closed_hourly" or ctx.get("last_closed_at")!=r["observed"]//3600*3600:
        raise ValueError("invalid regime context")
    if not all(perf.finite(ctx.get(k)) for k in ("vol_ratio","forecast24","return24","return168")):
        raise ValueError("invalid context values")
    return ctx["regime"],horizon

def build(rows,now):
    by_regime=collections.defaultdict(list)
    by_horizon=collections.defaultdict(list)
    by_regime_strategy=collections.defaultdict(list)
    by_asset_regime=collections.defaultdict(list)
    for r in rows:
        reg,hor=labels(r)
        by_regime[reg].append(r)
        by_horizon[hor].append(r)
        by_regime_strategy[(reg,r["p"]["strategy"])].append(r)
        by_asset_regime[(r["p"]["asset"],reg)].append(r)
    def compact(rs):
        m=perf.metrics(rs,now)
        return {k:m[k] for k in ("observations","settled","pending","distinct_asset_expiries","hypothetical_win_rate","mean_hypothetical_pnl","mean_return_on_max_loss","profit_factor","cluster_weighted_brier","evidence_status")}
    return dict(schema=1,mode="hypothetical_regime_research",generated_at=now,
        observations=len(rows),context_coverage=len(rows)-len(by_regime["unknown"]),
        legacy_unknown_context=len(by_regime["unknown"]),
        by_regime={k:compact(by_regime[k]) for k in REGIMES},
        by_horizon={k:compact(by_horizon[k]) for k in HORIZONS},
        by_regime_strategy={k:{s:compact(by_regime_strategy[(k,s)]) for s in perf.STRATEGIES} for k in REGIMES},
        by_asset_regime={a:{k:compact(by_asset_regime[(a,k)]) for k in REGIMES} for a in ("BTC","ETH")},
        execution_enabled=False,actual_profitability_verified=False,automatic_updates=False,
        limitations=["unknown entry regimes are not retrospectively inferred","hypothetical expiry outcomes only","overlapping observations are not independent trades","descriptive subgroup evidence, not a strategy ranking"])

def read(path):
    with sqlite3.connect(pathlib.Path(path).resolve().as_uri()+"?mode=ro",uri=True,timeout=5) as c:
        c.execute("PRAGMA query_only=ON")
        raw=c.execute("SELECT id,observed,expiry,payload,outcome FROM observations ORDER BY observed,id LIMIT ?",(perf.MAX_ROWS+1,)).fetchall()
    if len(raw)>perf.MAX_ROWS:raise ValueError("journal capacity")
    return [perf.validated(r) for r in raw]

class Tests(unittest.TestCase):
    def fixture(self,context=True,hours=24):
        p=dict(asset="BTC",strategy="iron_condor",observed_at=72000,fill_verified=False,fee_verified=False,max_loss=10.,probabilities={k:.6 for k in perf.MODELS})
        if context:p["market_context"]=dict(regime="range",history_source="coinbase_spot_closed_hourly",last_closed_at=72000,vol_ratio=1.,forecast24=.8,return24=.01,return168=-.02)
        return perf.validated(("a",72000,72000+hours*3600,json.dumps(p),None))
    def test_labels(self):self.assertEqual(labels(self.fixture()),("range","2h_to_24h"))
    def test_legacy(self):self.assertEqual(labels(self.fixture(False)),("unknown","2h_to_24h"))
    def test_horizon(self):
        self.assertEqual(labels(self.fixture(hours=48))[1],"24h_to_72h")
        self.assertEqual(labels(self.fixture(hours=100))[1],"72h_to_168h")
    def test_future_context(self):
        r=self.fixture();r["p"]["market_context"]["last_closed_at"]+=3600
        with self.assertRaises(ValueError):labels(r)
    def test_group(self):
        d=build([self.fixture(),self.fixture(False)],80000)
        self.assertEqual(d["context_coverage"],1);self.assertEqual(d["legacy_unknown_context"],1)
        self.assertEqual(d["by_regime_strategy"]["range"]["iron_condor"]["pending"],1)
        self.assertIsNone(d["by_regime"]["range"]["hypothetical_win_rate"])
    def test_empty(self):
        d=build([],80000);self.assertEqual(d["observations"],0);self.assertFalse(d["execution_enabled"])

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");p.add_argument("--db");p.add_argument("--output");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not a.db:p.error("journal required")
    now=int(time.time());rows=read(a.db)
    if any(r["observed"]>now or (r["o"] is not None and r["o"]["reconciled_at"]>now) for r in rows):raise ValueError("future evidence")
    d=build(rows,now)
    if a.output:perf.publish(a.output,d)
    print(json.dumps({k:d[k] for k in ("observations","context_coverage","legacy_unknown_context","execution_enabled")}|{"regime_counts":{k:v["observations"] for k,v in d["by_regime"].items()},"horizon_counts":{k:v["observations"] for k,v in d["by_horizon"].items()}},allow_nan=False))
