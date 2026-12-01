"""Fixed chronological folds, frozen inputs and block-bootstrap stress tests."""
import argparse
import csv
import hashlib
import gzip
import json
import random
from datetime import date
from pathlib import Path
from btc_v2_research.qa import inspect_decision
from btc_v2_research.history import candles, unpack
from btc_v2_research.replay import Costs, simulate, summarize
from btc_v2_research.technicals import Bar,features,disagreement

def bootstrap(curve, seed=826, runs=1000, block=7):
    rng=random.Random(seed)
    returns=[b/a for a,b in zip(curve,curve[1:])]
    draws=[]
    for _ in range(runs):
        r=[]
        while len(r)<len(returns):
            start=rng.randrange(len(returns))
            r.extend(returns[(start+j)%len(returns)] for j in range(block))
        wealth=peak=1
        dd=0
        for x in r[:len(returns)]:
            wealth*=x
            peak=max(peak,wealth)
            dd=max(dd,1-wealth/peak)
        draws.append((wealth-1,dd))
    return {"seed":seed,"draws":runs,"block_days":block,
            "return_p05_pct":100*sorted(x for x,_ in draws)[runs//20],
            "drawdown_p95_pct":100*sorted(y for _,y in draws)[runs*95//100]}

def study(bars,marks,rates,oi,start_year,audit=None):
    f=features(bars)
    for i in range(199,len(bars)):
        prev,cur=bars[i-1],bars[i]
        if prev.day in oi and cur.day in oi:
            f[i]["oi_divergence"]=disagreement(cur.close-prev.close,oi[cur.day]-oi[prev.day])
    indices=[i for i,b in enumerate(bars) if i>=200 and b.day.year>=start_year]
    if not indices:
        raise ValueError("no eligible out-of-sample observations")
    first,last=indices[0],indices[-1]
    result,curve,trades=simulate(bars,f,marks,rates,first,last,audit=audit)
    # Tag session exposure using only the preceding 90 completed daily returns.
    environment={}
    counts={}
    for i in indices:
        trailing=bars[i-1].close/bars[i-91].close-1
        label="bull" if trailing>.15 else "bear" if trailing<-.15 else "sideways"
        environment[str(bars[i].day)]=label
        counts[label]=counts.get(label,0)+1
    attribution={label:{"observed_days":n,"trades":0,"wins":0,"liquidations":0,
                        "net_pnl_in_initial_equity":0.} for label,n in counts.items()}
    for trade in trades:
        bucket=attribution[environment[trade["opened"]]]
        bucket["trades"]+=1
        bucket["wins"]+=int(trade["net"]>0)
        bucket["liquidations"]+=int(trade["exit"]=="liquidation")
        bucket["net_pnl_in_initial_equity"]+=trade["net"]
    folds={}
    for year in sorted({bars[i].day.year for i in indices}):
        group=[i for i in indices if bars[i].day.year==year]
        a,z=group[0],group[-1]
        folds[year]=simulate(bars,f,marks,rates,a,z)[0]
    benchmarks={"cash":summarize([1.]*(len(indices)+1),[]),
                "ema_bracket":simulate(bars,f,marks,rates,first,last,"ema")[0],
                "unlevered_buy_hold_gross":summarize([bars[first].open]+[bars[i].close for i in indices],[])}
    sensitivity={}
    for label,cost,threshold in (("adx20",Costs(),20),("adx30",Costs(),30),
                                 ("double_costs",Costs(fee=.00118,slip=.0006),25),
                                 ("stop_first",Costs(liquidation_first=False),25)):
        sensitivity[label]=simulate(bars,f,marks,rates,first,last,cost=cost,threshold=threshold)[0]
    return {"start":str(bars[first].day),"end":str(bars[last].day),"days":len(indices),"adaptive":result,
            "market_environment":attribution,"annual_forward_folds":folds,"baselines":benchmarks,"sensitivity":sensitivity,"bootstrap":bootstrap(curve)}

def source_bytes(path):
    return gzip.decompress(path.read_bytes()) if path.suffix==".gz" else path.read_bytes()

def load(path,kind):
    if kind=="delta":
        days=unpack(json.loads(source_bytes(path)))
        bars=candles(days["trade"])
        marks=days["mark"]
        rates={d:r["close"]/100 for d,r in days["funding"].items()}
        oi={d:r["close"] for d,r in days["oi"].items()}
    else:
        with path.open() as fp:
            bars=[Bar(date.fromisoformat(r["Date"]),*(float(r[k]) for k in ("Open","High","Low","Close","Volume")))
                  for r in csv.DictReader(fp) if r["Date"]<="2024-01-19"]
        marks={b.day:vars(b) for b in bars}
        rates={b.day:.0001 for b in bars}
        oi={}
    return bars,marks,rates,oi

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("kind",choices=("delta","spot_proxy"))
    p.add_argument("path",type=Path)
    p.add_argument("--start-year",type=int,required=True)
    p.add_argument("--journal",type=Path)
    args=p.parse_args()
    from contextlib import nullcontext
    with (args.journal.open("x") if args.journal else nullcontext()) as fp:
        try:
            result=study(*load(args.path,args.kind),args.start_year,
                         audit=(lambda event: fp.write(json.dumps({**event,"qa_issues":inspect_decision(event)["issues"]},allow_nan=False)+"\n")) if fp else None)
        except (ValueError, OSError, KeyError, TypeError, ArithmeticError) as exc:
            if fp:
                fp.write(json.dumps({"status":"research_error","error":type(exc).__name__,"detail":str(exc)})+"\n")
            raise
    print(json.dumps({"source":args.kind,"sha256":hashlib.sha256(source_bytes(args.path)).hexdigest(),**result},
                     allow_nan=False,indent=2))
