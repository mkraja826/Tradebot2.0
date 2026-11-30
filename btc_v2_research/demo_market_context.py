"""Live observation boundary; upstream collection remains separately injected."""
import math
from btc_v2_research.intraday_signals import signal
from btc_v2_research.weighted_features import evaluate

class Observation:
    def __init__(self,row,fields):
        self.row=row
        self.fields=fields
    def at(self,asof,max_age):
        r=self.row
        if not isinstance(r,dict) or r.get("coverage_verified") is not True:
            return None
        try:
            event,available=float(r["event_time"]),float(r["available_at"])
            if not all(math.isfinite(x) for x in (event,available)) or not event<=available<=asof or asof-event>max_age:
                return None
            if not all(math.isfinite(float(r[k])) for k in self.fields):
                return None
            return dict(r,**{k:float(r[k]) for k in self.fields})
        except (KeyError,TypeError,ValueError,OverflowError):
            return None

def market_context(*,five,fifteen,hour,asof,flow=None,oi=None,funding=None,book=None,macro=None,liquidations=None):
    if not isinstance(asof,int) or asof<=0:
        raise ValueError("invalid evaluation time")
    # Caller supplies validated, ordered BTC candle histories.
    for rows,step in ((five,300),(fifteen,900),(hour,3600)):
        if not isinstance(rows,list) or not rows:
            raise ValueError("missing candle history")
        for row in rows:
            o,h,l,c=(float(row[k]) for k in ("open","high","low","close"))
            if not all(math.isfinite(v) and v>0 for v in (o,h,l,c)) or l>min(o,c) or h<max(o,c):
                raise ValueError("invalid candle prices")
        times=[r["time"] for r in rows]
        if any(type(t) is not int or t<=0 for t in times):
            raise ValueError("invalid candle timestamps")
        completed=[t for t in times if t+step<=asof]
        if not completed or asof-(completed[-1]+step)>=step:
            raise ValueError("stale completed candles")
        if any(t%step for t in times) or any(b-a!=step for a,b in zip(times,times[1:])):
            raise ValueError("invalid candle continuity")
    context=signal(five,fifteen,hour,asof)
    weighted=evaluate(context,asof,Observation(flow,("delta_ratio",)),
        Observation(oi,("change_pct",)),Observation(funding,("funding_rate",)),
        Observation(book,("imbalance",)),macro=macro,liquidations=liquidations)
    return dict(context=context,weighted=weighted,execution_eligible=False)
