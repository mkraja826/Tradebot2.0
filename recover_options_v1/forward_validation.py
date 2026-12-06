"""Prospective public quote research journal, not a trading or fill ledger.
Record fixed-recipe hypothetical bundles before expiry; reconcile only with
consistent expired public contract values. No account or broker access.
"""
import argparse, collections, hashlib, json, math, pathlib, sqlite3, statistics, tempfile, time, unittest
import historical_audit as hist
import probability as prob
import quote_quality as qq
import regime, scanner, strategies as st, volatility as vol

MAX_RECORDS=20000
MODELS=("normal","bootstrap","low_vol","high_vol")

def canonical(x):return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False)

def connect(path):
    c=sqlite3.connect(path,timeout=5)
    c.execute("CREATE TABLE IF NOT EXISTS observations(id TEXT PRIMARY KEY, observed INTEGER NOT NULL, expiry INTEGER NOT NULL, payload TEXT NOT NULL, outcome TEXT)")
    return c

REGIMES=('breakout_up','breakout_down','reversal_candidate','volatile','trend_up','trend_down','compression','range','uncertain')

def record(c,candidate,forecast,rows,now,context=None):
    expiry=int(vol.expiry(candidate["expiry"]))
    if not 7200<=expiry-now<=604800:raise ValueError("invalid observation horizon")
    if candidate["execution_enabled"] is not False or forecast["execution_enabled"] is not False:raise ValueError("not research")
    legs=[st.Leg(**l) for l in candidate["legs"]]
    m=st.metrics(legs,candidate["fee_reserve"])
    if not m["max_loss"] or m["unlimited_loss"]:raise ValueError("unsupported risk")
    enriched=[]
    for l in legs:
        matches=[r for r in rows if r["underlying"]==candidate["asset"] and r["expiry_code"]==candidate["expiry"] and r["strike"]==l.strike and r["option_type"]==("call_options" if l.kind=="C" else "put_options") and r["contract_value"]==l.multiplier]
        if len(matches)!=1 or qq.classify(matches[0])!="research_eligible" or matches[0]["received_at"]!=now:raise ValueError("invalid leg provenance")
        r=matches[0]
        if l.premium!=(r["ask"] if l.qty>0 else r["bid"]):raise ValueError("premium mismatch")
        enriched.append(dict(kind=l.kind,strike=l.strike,qty=l.qty,premium=l.premium,multiplier=l.multiplier,symbol=r["symbol"]))
    predictions={k:forecast["scenarios"][k]["probability_profit"] for k in MODELS}
    if not all(math.isfinite(x) and 0<=x<=1 for x in predictions.values()):raise ValueError("invalid probability")
    # First available observation per asset/expiry/recipe/multiplier per UTC day.
    # Retain negative as well as positive forecasts to avoid winner selection.
    key=canonical([candidate["asset"],candidate["expiry"],candidate["strategy"],legs[0].multiplier,now//86400])
    id=hashlib.sha256(key.encode()).hexdigest()
    payload=dict(asset=candidate["asset"],expiry=candidate["expiry"],strategy=candidate["strategy"],observed_at=now,legs=enriched,fee_reserve=candidate["fee_reserve"],max_loss=m["max_loss"],probabilities=predictions,robust_positive=forecast["robust_positive"],source="production_public_ticker",fill_verified=False,fee_verified=False)
    if context is not None:
        if context.get('regime') not in REGIMES or context.get('history_source')!='coinbase_spot_closed_hourly' or context.get('last_closed_at')!=now//3600*3600:
            raise ValueError('invalid market context provenance')
        if not all(type(context.get(k)) in (int,float) and math.isfinite(context[k]) for k in ('vol_ratio','forecast24','return24','return168')):
            raise ValueError('invalid market context values')
        payload['market_context']={k:context[k] for k in ('regime','history_source','last_closed_at','vol_ratio','forecast24','return24','return168')}
    if c.execute("SELECT 1 FROM observations WHERE id=?",(id,)).fetchone():return False
    if c.execute("SELECT count(*) FROM observations").fetchone()[0]>=MAX_RECORDS:raise ValueError("journal capacity")
    c.execute("INSERT INTO observations VALUES(?,?,?,?,NULL)",(id,now,expiry,canonical(payload)))
    return True

def reconcile(c,groups,now):
    updated=0
    for id,payload,expiry in c.execute("SELECT id,payload,expiry FROM observations WHERE outcome IS NULL AND expiry<=? ORDER BY expiry LIMIT 1000",(now,)).fetchall():
        p=json.loads(payload);rows=groups.get((p["asset"],p["expiry"]),[])
        if not rows or any(r["timestamp"]!=expiry for r in rows):continue
        validation=hist.reconstruct(rows)
        if not validation.get("verified"):continue
        symbols={r["symbol"]:r for r in rows}
        if len(symbols)!=len(rows):continue
        if any(l["symbol"] not in symbols or symbols[l["symbol"]]["multiplier"]!=l["multiplier"] or symbols[l["symbol"]]["strike"]!=l["strike"] or symbols[l["symbol"]]["kind"]!=l["kind"] for l in p["legs"]):continue
        pnl=sum(l["qty"]*l["multiplier"]*(symbols[l["symbol"]]["settlement"]-l["premium"]) for l in p["legs"])-p["fee_reserve"]
        out=dict(hypothetical_expiry_pnl=pnl,profitable=pnl>0,settlement_index=validation["implied_index"],reconciled_at=now,actual_fill_verified=False)
        c.execute("UPDATE observations SET outcome=? WHERE id=? AND outcome IS NULL",(canonical(out),id));updated+=1
    return updated

def summary(c):
    total,pending=c.execute("SELECT count(*),count(*)-count(outcome) FROM observations").fetchone()
    scores={k:[] for k in MODELS};wins=[];clusters=set()
    for payload,outcome in c.execute("SELECT payload,outcome FROM observations WHERE outcome IS NOT NULL"):
        p,o=json.loads(payload),json.loads(outcome);y=int(o["profitable"]);wins.append(y);clusters.add((p["asset"],p["expiry"]))
        for k in MODELS:scores[k].append((p["probabilities"][k]-y)**2)
    return dict(observations=total,pending=pending,settled=len(wins),distinct_asset_expiries=len(clusters),hypothetical_win_rate=statistics.mean(wins) if wins else None,brier={k:statistics.mean(v) if v else None for k,v in scores.items()},execution_enabled=False,actual_profitability_verified=False,calibrated=False)

def capture(c,paths=1000):
    end=int(time.time())//3600*3600
    models={};contexts={}
    for asset in ("BTC","ETH"):
        seq=regime.spot(asset,end)
        r=regime.logreturns([p for t,p in seq]);models[asset]=(r,vol.fit_garch(r))
        contexts[asset]=dict(regime.classify(seq),history_source='coinbase_spot_closed_hourly',last_closed_at=seq[-1][0]+3600)
    rows=scanner.public_rows(scanner.PROD);now=rows[0]["received_at"]
    if now//3600*3600!=end:raise ValueError("hour boundary; retry next run")
    good=[r for r in rows if qq.classify(r)=="research_eligible"]
    candidates=list(st.candidates(good,now));n=0
    for candidate in candidates:
        forecast=prob.evaluate(candidate,*models[candidate["asset"]],now,paths)
        n+=record(c,candidate,forecast,good,now,contexts[candidate['asset']])
    return n,len(candidates)

class Tests(unittest.TestCase):
    def fixture(self):
        now=int(vol.expiry("081226"))-86400
        cand=dict(asset="BTC",expiry="081226",strategy="bull_call_debit",execution_enabled=False,fee_reserve=.1,legs=[dict(kind="C",strike=100.,qty=1,premium=5.,multiplier=1.),dict(kind="C",strike=110.,qty=-1,premium=2.,multiplier=1.)])
        f=dict(execution_enabled=False,robust_positive=False,scenarios={k:dict(probability_profit=.6) for k in MODELS})
        rows=[dict(symbol="C-BTC-"+str(k)+"-081226",underlying="BTC",expiry_code="081226",option_type="call_options",strike=float(k),contract_value=1.,bid=b,ask=a,received_at=now,exchange_timestamp=(now-1)*10**6) for k,b,a in [(100,4.8,5.),(110,2.,2.1)]]
        return now,cand,f,rows
    def test_record(self):
        with tempfile.TemporaryDirectory() as d,connect(pathlib.Path(d)/"db") as c:
            now,p,f,r=self.fixture()
            self.assertTrue(record(c,p,f,r,now));self.assertFalse(record(c,p,f,r,now))
            self.assertEqual(summary(c)["pending"],1)
    def test_mismatch(self):
        with tempfile.TemporaryDirectory() as d,connect(pathlib.Path(d)/"db") as c:
            now,p,f,r=self.fixture();p["legs"][0]["premium"]=4.
            with self.assertRaises(ValueError):record(c,p,f,r,now)
    def test_settlement(self):
        with tempfile.TemporaryDirectory() as d,connect(pathlib.Path(d)/"db") as c:
            now,p,f,r=self.fixture();record(c,p,f,r,now)
            expiry=now+86400
            rows=[dict(symbol=x["symbol"],asset="BTC",expiry="081226",timestamp=expiry,strike=x["strike"],kind="C",settlement=120-x["strike"],multiplier=1.) for x in r]
            groups={("BTC","081226"):rows}
            self.assertEqual(reconcile(c,groups,expiry-1),0)
            self.assertEqual(reconcile(c,groups,expiry),1)
            self.assertEqual(reconcile(c,groups,expiry),0)
            s=summary(c);self.assertEqual(s["hypothetical_win_rate"],1);self.assertAlmostEqual(s["brier"]["normal"],.16)
    def test_missing_leg(self):
        with tempfile.TemporaryDirectory() as d,connect(pathlib.Path(d)/"db") as c:
            now,p,f,r=self.fixture();record(c,p,f,r,now)
            expiry=now+86400
            rows=[dict(symbol="other"+str(k),asset="BTC",expiry="081226",timestamp=expiry,strike=k,kind="C",settlement=120-k,multiplier=1.) for k in (90,95)]
            self.assertEqual(reconcile(c,{("BTC","081226"):rows},expiry),0)
    def test_context(self):
        with tempfile.TemporaryDirectory() as d,connect(pathlib.Path(d)/"db") as c:
            now,p,f,r=self.fixture()
            ctx=dict(regime="range",history_source="coinbase_spot_closed_hourly",last_closed_at=now//3600*3600,vol_ratio=1.,forecast24=.8,return24=.01,return168=-.02)
            self.assertTrue(record(c,p,f,r,now,ctx))
            self.assertEqual(json.loads(c.execute("SELECT payload FROM observations").fetchone()[0])["market_context"],ctx)
    def test_context_future(self):
        with tempfile.TemporaryDirectory() as d,connect(pathlib.Path(d)/"db") as c:
            now,p,f,r=self.fixture()
            ctx=dict(regime="range",history_source="coinbase_spot_closed_hourly",last_closed_at=now//3600*3600+3600,vol_ratio=1.,forecast24=.8,return24=.01,return168=-.02)
            with self.assertRaises(ValueError):record(c,p,f,r,now,ctx)
    def test_invalid_probability(self):
        with tempfile.TemporaryDirectory() as d,connect(pathlib.Path(d)/"db") as c:
            now,p,f,r=self.fixture();f["scenarios"]["normal"]["probability_profit"]=1.1
            with self.assertRaises(ValueError):record(c,p,f,r,now)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");p.add_argument("--db");p.add_argument("--capture",action="store_true");p.add_argument("--settle",action="store_true")
    a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not a.db:p.error("dedicated journal required")
    with connect(a.db) as c:
        n=0;attempted=0;updated=0
        if a.capture:n,attempted=capture(c)
        if a.settle and c.execute("SELECT 1 FROM observations WHERE outcome IS NULL AND expiry<=? LIMIT 1",(int(time.time()),)).fetchone():
            _,groups=hist.audit(hist.catalog(10));updated=reconcile(c,groups,int(time.time()))
        print(canonical(dict(added=n,attempted=attempted,updated=updated,**summary(c))))
