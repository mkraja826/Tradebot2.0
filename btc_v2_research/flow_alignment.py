"""Research-only causal alignment; never upgrades unverified source coverage."""
from bisect import bisect_right
import math

def reconstruct(rows):
    out=[]
    cumulative=0.
    previous=None
    for row in rows:
        t=row["bucket_end"]
        ratio=row["delta_ratio"]
        volume=row["notional_usdt"]
        if not isinstance(t,int) or t%30 or (previous is not None and t<=previous):
            raise ValueError("invalid bucket sequence")
        if not math.isfinite(ratio) or abs(ratio)>1 or not math.isfinite(volume) or volume<=0:
            raise ValueError("invalid flow")
        reset=previous is None or t-previous!=30 or (t-1)//86400!=(previous-1)//86400
        if reset:
            cumulative=0.
        cumulative+=ratio*volume
        out.append(dict(row,cvd_usdt=cumulative,session_reset=reset))
        previous=t
    return out

class AsOf:
    def __init__(self,rows):
        self.rows=list(rows)
        self.times=[r["available_at"] for r in self.rows]
        if any(not math.isfinite(t) for t in self.times) or any(a>=b for a,b in zip(self.times,self.times[1:])):
            raise ValueError("invalid availability sequence")
        if any(r.get("event_time",r.get("bucket_end",t))>t for r,t in zip(self.rows,self.times)):
            raise ValueError("availability precedes event")

    def at(self,asof,max_age):
        if not math.isfinite(asof) or not math.isfinite(max_age) or max_age<0:
            raise ValueError("invalid lookup")
        i=bisect_right(self.times,asof)-1
        if i<0 or asof-self.times[i]>max_age:
            return None
        return dict(self.rows[i])

def align(candle_open,flow,oi,funding,book):
    return dict(asof=candle_open,flow=flow.at(candle_open,30),oi=oi.at(candle_open,300),funding=funding.at(candle_open,28800),book=book.at(candle_open,15),execution_eligible=False)
