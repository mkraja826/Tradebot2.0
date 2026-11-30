"""Historical research features; no verified live availability."""
from datetime import date,timedelta
from btc_v2_research.flow_history import fetch_day
from btc_v2_research.derivatives_history import fetch_oi,fetch_funding
from btc_v2_research.depth_history import fetch_depth
from btc_v2_research.flow_alignment import AsOf,reconstruct
from btc_v2_research.flow_experiment import evaluate

def assemble(start,end):
    start,end=date.fromisoformat(start),date.fromisoformat(end)
    if not 0<(end-start).days<=31:
        raise ValueError("require 1 to 31 days")
    flow,oi,book,funding=[],[],[],[]
    months=set()
    coverage=[]
    day=start
    while day<end:
        d=day.isoformat()
        f,o,b=fetch_day(d),fetch_oi(d),fetch_depth(d)
        if not f or not o or not b:
            raise ValueError("empty source on "+d)
        flow.extend(f)
        oi.extend(o)
        book.extend(b)
        months.add(d[:7])
        coverage.append(dict(day=d,flow=len(f),oi=len(o),depth=len(b),paired=sum(r["paired"] for r in b)))
        day+=timedelta(days=1)
    unique={}
    for month in sorted(months):
        for r in fetch_funding(month):
            t=r["event_time"]
            if t in unique and unique[t]!=r:
                raise ValueError("conflicting funding observation")
            unique[t]=r
    funding=[unique[t] for t in sorted(unique)]
    indexes=(AsOf(reconstruct(flow)),AsOf(oi),AsOf(funding),AsOf(book))
    return indexes,coverage

def evaluator(indexes):
    def decision(context,asof):
        return evaluate(context,asof,*indexes)
    return decision
