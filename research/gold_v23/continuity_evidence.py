"""Report the supplied frame and independent tape snapshots. Never attach or repair."""
from collections import Counter
from contextlib import closing
from decimal import Decimal
from .backtest_features import orb_windows,vwap_at,bar5
from .opening_range_breakout import opening_range


def inspect_prints(bar, rows):
    if len(rows)>10000:return {"status":"sample_limit"}
    prices=[Decimal(p) for _,p,_ in rows]
    total=sum((Decimal(n) for _,_,n in rows),Decimal(0))
    exact=total==Decimal(str(bar.volume))
    shape=(prices[0],max(prices),min(prices),prices[-1]) if prices else None
    ohlc=(tuple(Decimal(str(n)) for n in (bar.open,bar.high,bar.low,bar.close))==shape
          if prices else bar.high==bar.low==bar.open==bar.close)
    return dict(status="matches" if exact and ohlc else "mismatch",
                volume=float(total),expected=bar.volume,volume_matches=exact,ohlc_matches=ohlc,
                # Identical prints can be genuine. Count only, never collapse.
                identical_prints=len(rows)-len(set(rows)),print_count=len(rows))


def sample_sources(bars,scope):
    from .tape_continuity import Reader,PATH,REST_PATH
    from .operational_entry import DATA_ROOT
    report={}
    for name,path in (("operational",DATA_ROOT/"v23-tape-operational.sqlite"),
                      ("continuous",PATH),("recent",REST_PATH)):
        try:
            reader=Reader(scope,path)
            with closing(reader.connect()) as db:
                db.execute("begin")
                reader.check(db)
                source=[]
                for b in bars:
                    start,end=b.start*1000000,b.end*1000000
                    ids=db.execute("select id from sessions where start_us<=? and through_us>=? order by id desc limit 17",(start,end)).fetchall()
                    if len(ids)>16:
                        source.append(dict(start=b.start,status="session_limit"))
                        continue
                    if not ids:source.append(dict(start=b.start,status="no_continuous_session"))
                    for (sid,) in ids:
                        rows=db.execute("select trade_us,price,contracts from prints where session_id=? and trade_us>=? and trade_us<? order by trade_us,rowid limit 10001",(sid,start,end)).fetchall()
                        source.append(dict(start=b.start,**inspect_prints(b,rows)))
                report[name]=source
        except Exception as exc:
            report[name]=[dict(status="unavailable",error=type(exc).__name__)]
    return report


class Coverage:
    def __init__(self):
        self.first={}
        self.previous=set()

    def observe(self,bars,at,scope=None,expected=720):
        if not bars:return {"status":"no_frame"}
        b=bars[-1]
        anchor=(b.end-1)//86400*86400
        daily=vwap_at(bars,anchor,b.end)
        prior=vwap_at(bars,anchor,b.end-300)
        slots=set(range(b.end-expected*300,b.end,300))
        absent=sorted(slots-{x.start for x in bars})
        gaps=[x for x in bars if x.prints is None]
        closed={x.start for x in bars if x.prints is not None}
        self.first={t:self.first.get(t,at) for t in closed}
        healed=sorted(closed & self.previous)
        self.previous={x.start for x in gaps}
        sessions=[]
        for w in orb_windows(b.end):
            if w.range_end<=b.end<w.entry_cutoff:
                opening=opening_range(w,[bar5(x) for x in bars if w.start<=x.start and x.end<=w.range_end],as_of=b.end)
                sessions.append(dict(anchor=w.start,range_ready=opening is not None,
                    vwap_ready=vwap_at(bars,w.start,b.end) is not None,
                    acceptance_possible=b.end>=w.range_end+600))
        status="outside_window" if not sessions else "in_session_missing"
        if any(s["range_ready"] and s["vwap_ready"] for s in sessions):
            status="ready" if any(s["acceptance_possible"] for s in sessions) else "waiting_for_acceptance"
        sample=[b]+[x for x in gaps[-8:] if x.start!=b.start]
        return dict(status="observed",boundary=b.end,rolling_complete=not gaps and not absent,
            missing_candles=absent,missing_tape=[x.start for x in gaps],certified=len(closed),
            daily_vwap=daily.value if daily else None,prior_vwap_ready=prior is not None,
            vwap_eligible=bool(daily and prior),opening_range=status,sessions=sessions,
            first_observed_certified_at=self.first.get(b.start),
            observed_lag_seconds=max(0,self.first[b.start]-b.end) if b.start in closed else None,
            recovered=[dict(start=t,first_seen=at,lag_seconds=at-t-300) for t in healed],
            source_sample=[x.start for x in sample],
            sources=sample_sources(sample,scope) if scope else {})
