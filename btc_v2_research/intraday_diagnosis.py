"""Descriptive diagnostics only; never select a strategy on this sample."""
import argparse
import json
from collections import Counter
from statistics import mean,median
from pathlib import Path

def diagnose(report):
    out={}
    for name,result in report["results"].items():
        trades=result["trades"]
        returns=[100*t["net"]/t["before"] for t in trades]
        wins=[r for r in returns if r>0]
        losses=[-r for r in returns if r<0]
        w=mean(wins) if wins else None
        l=mean(losses) if losses else None
        out[name]={"trades":len(trades),"exit_counts":dict(Counter(t["exit"] for t in trades)),
                   "average_win_pct":w,"average_loss_magnitude_pct":l,
                   "break_even_win_pct":100*l/(w+l) if w and l else None,
                   "expectancy_pct":mean(returns) if returns else None,
                   "median_bar_inclusive_minutes":median((t["closed"]-t["opened"]+300)/60 for t in trades) if trades else None,
                   "losses_exit_bar_within_30m":sum(t["net"]<0 and 0<=t["closed"]-t["opened"]<1800 for t in trades)}
    return {"mode":"descriptive_in_sample_only","input_sha256":report["input_sha256"],"results":out,
            "limitations":["No gross cost attribution in original trade ledger","No causal market regime attribution","Break-even assumes unchanged conditional payoff magnitudes"]}

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("report",type=Path)
    a=p.parse_args()
    print(json.dumps(diagnose(json.loads(a.report.read_text())),indent=2,allow_nan=False))
