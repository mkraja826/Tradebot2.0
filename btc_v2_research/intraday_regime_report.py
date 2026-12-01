"""Group completed research trades by causal entry context, without selecting filters."""
import argparse
import json
from collections import defaultdict
from statistics import mean
from pathlib import Path

def metrics(rows):
    returns=[t["net"]/t["before"] for t in rows]
    wins=sum(r for r in returns if r>0)
    losses=-sum(r for r in returns if r<0)
    costs=[(t["entry_fee"]+t["exit_fee"]-t["funding_payment"]+t["entry_slippage"]+t["exit_slippage"])/t["before"] for t in rows]
    return {"trades":len(rows),"win_rate_pct":100*sum(r>0 for r in returns)/len(rows),
            "expectancy_pct":100*mean(returns),"normalized_profit_factor":wins/losses if losses else None,
            "mean_modeled_cost_pct":100*mean(costs),"liquidations":sum(t["exit"]=="liquidation" for t in rows),
            "small_sample":len(rows)<30}

def report(doc):
    out={}
    for name,result in doc["results"].items():
        groups=defaultdict(list)
        for t in result["trades"]:
            r=t["entry_context"]["regime"]
            trend=r.get("trend","unknown")
            vol=r.get("volatility","unknown")
            aligned="unknown" if trend=="unknown" else "weak" if trend=="range_or_weak" else "aligned" if (trend=="bullish")== (t["side"]==1) else "opposed"
            for key in ("all",f"trend:{trend}",f"volatility:{vol}",f"alignment:{aligned}",f"joint:{aligned}:{vol}"):
                groups[key].append(t)
        out[name]={k:metrics(v) for k,v in sorted(groups.items())}
    return {"mode":"descriptive_only","input_sha256":doc["input_sha256"],"results":out,"limitations":["Overlapping groups are not additive","Normalized profit factor uses account-relative returns","Small sample flag is descriptive, not statistical significance","No filter selection or execution authorization"]}

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("report",type=Path)
    a=p.parse_args()
    print(json.dumps(report(json.loads(a.report.read_text())),indent=2,allow_nan=False))
