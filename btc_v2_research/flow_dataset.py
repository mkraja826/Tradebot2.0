"""Historical research features; no verified live availability."""
from datetime import date,timedelta
import json,os
from pathlib import Path
from urllib.error import HTTPError
from btc_v2_research.flow_history import fetch_day
from btc_v2_research.derivatives_history import fetch_oi,fetch_funding
from btc_v2_research.depth_history import fetch_depth
from btc_v2_research.flow_alignment import AsOf,reconstruct
from btc_v2_research.flow_experiment import evaluate

def assemble(start,end):
    start,end=date.fromisoformat(start),date.fromisoformat(end)
    if not 0<(end-start).days<=31:
        raise ValueError("require 1 to 31 days")
    cache=os.environ.get('BTC_RESEARCH_FLOW_CACHE')
    target=Path(cache)/f'{start}_{end}.json' if cache else None
    if target is not None and target.is_file():
        if target.stat().st_size>128*1024*1024:
            raise ValueError('cached dataset exceeds limit')
        data=json.loads(target.read_text())
        if data['window']!=[str(start),str(end)]:
            raise ValueError('cache window mismatch')
        return tuple(AsOf(rows) for rows in data['rows']),data['coverage']
    flow,oi,book,funding=[],[],[],[]
    months=set()
    coverage=[]
    day=start
    while day<end:
        d=day.isoformat()
        rejected_oi=[]
        f,o=fetch_day(d),fetch_oi(d,quarantine=rejected_oi)
        depth_status='available'
        try:
            b=fetch_depth(d)
        except HTTPError as exc:
            if exc.code!=404:
                raise
            b=[]
            depth_status='missing_http_404'
        if not f or not o or (not b and depth_status=='available'):
            raise ValueError("empty source on "+d)
        flow.extend(f)
        oi.extend(o)
        book.extend(b)
        months.add(d[:7])
        coverage.append(dict(day=d,flow=len(f),oi=len(o),depth=len(b),paired=sum(r["paired"] for r in b),depth_status=depth_status,oi_quarantine=rejected_oi))
        day+=timedelta(days=1)
    unique={}
    for month in sorted(months):
        for r in fetch_funding(month):
            t=r["event_time"]
            if t in unique and unique[t]!=r:
                raise ValueError("conflicting funding observation")
            unique[t]=r
    funding=[unique[t] for t in sorted(unique)]
    rows=[reconstruct(flow),oi,funding,book]
    indexes=tuple(AsOf(r) for r in rows)
    if target is not None and all(r['depth_status']=='available' and not r['oi_quarantine'] for r in coverage):
        raw=json.dumps(dict(window=[str(start),str(end)],rows=rows,coverage=coverage),allow_nan=False,separators=(',',':'))
        if len(raw.encode())<=128*1024*1024:
            target.parent.mkdir(parents=True,exist_ok=True)
            temp=target.with_suffix('.tmp')
            temp.write_text(raw)
            temp.replace(target)
    return indexes,coverage

def evaluator(indexes):
    def decision(context,asof):
        return evaluate(context,asof,*indexes)
    return decision
