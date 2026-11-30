"""Public production-market observations only; no authenticated trading calls."""
import time
from btc_v2_research.intraday_history import fetch,validate,RESOLUTIONS

def collect(*, clock=time.time, fetcher=fetch, bars=240):
    if type(bars) is not int or not 60<=bars<=500:
        raise ValueError("invalid history window")
    asof=int(clock())
    result={"asof":asof}
    for resolution,key in (("5m","five"),("15m","fifteen"),("1h","hour")):
        step=RESOLUTIONS[resolution]
        end=asof//step*step
        start=end-bars*step
        rows=fetcher("BTCUSD",resolution,start,end-step)
        result[key]=validate(rows,start,end,step)
    finished=int(clock())
    if finished<asof or finished-asof>90 or finished//300!=asof//300:
        raise ValueError("snapshot collection exceeded freshness window")
    return result


def evaluate_live(*, observations=None, clock=time.time, fetcher=fetch):
    from btc_v2_research.demo_market_context import market_context
    candles=collect(clock=clock,fetcher=fetcher)
    extra={} if observations is None else observations(candles["asof"])
    allowed={"flow","oi","funding","book","macro","liquidations"}
    if not isinstance(extra,dict) or set(extra)-allowed:
        raise ValueError("unexpected observation fields")
    return market_context(**candles,**extra)
