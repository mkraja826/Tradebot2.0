"""Dedicated mark-price hybrid research collection. No credentials or orders."""
from .gold_v2_mark_reference import collect_mark
from .gold_v2_mark_aggregation import collect as collect_exact
from .gold_v2_mark_model import evaluate_mark
from .gold_v2_engine import quality
from .gold_v2_feed_diagnostics import anomalies
from .gold_v2_hybrid import MARK_SOURCE
from concurrent.futures import ThreadPoolExecutor

def observe_mark(demo,reference,stamp,*,capture=None,adaptive_entry=False):
    def ref_reader(params):return reference.get("/v2/history/candles",params)
    def demo_reader(params):return demo._request("GET","/v2/history/candles",params=params)["result"]
    with ThreadPoolExecutor(max_workers=3) as pool:
        a=pool.submit(collect_mark,ref_reader,stamp)
        b=pool.submit(collect_mark,demo_reader,stamp)
        c=pool.submit(collect_exact,ref_reader,"5m",300,stamp//900*900,750)
        primary,health=a.result()
        peer,peer_health=b.result()
        fine=c.result()
    hourly={}; bars=primary.get(3600,[])
    if quality(bars,3600,stamp)=="historical_extreme_range_unverified":
        flags=anomalies(bars)
        # Bound request volume; excessive anomalies fail closed.
        if len(flags)<=4 and all(x["close_timestamp"]!=bars[-1].ts for x in flags):
            with ThreadPoolExecutor(max_workers=4) as pool:
                pending={x["close_timestamp"]:(
                    pool.submit(collect_exact,ref_reader,"5m",300,x["close_timestamp"],12),
                    pool.submit(collect_exact,demo_reader,"5m",300,x["close_timestamp"],12))
                    for x in flags}
                for t,(a,b) in pending.items():
                    try:hourly[t]=(a.result(),b.result())
                    except Exception:pass
    kwargs={"hourly_evidence":hourly} if hourly else {}
    five_minute={}; bars=primary.get(300,[])
    if quality(bars,300,stamp)=="historical_extreme_range_unverified":
        flags=anomalies(bars)
        # Bound request volume; excessive anomalies fail closed.
        if len(flags)<=4 and all(x["close_timestamp"]!=bars[-1].ts for x in flags):
            with ThreadPoolExecutor(max_workers=4) as pool:
                pending={x["close_timestamp"]:(
                    pool.submit(collect_exact,ref_reader,"1m",60,x["close_timestamp"],5),
                    pool.submit(collect_exact,demo_reader,"1m",60,x["close_timestamp"],5))
                    for x in flags}
                for t,(a,b) in pending.items():
                    try:five_minute[t]=(a.result(),b.result())
                    except Exception:pass
    if five_minute:kwargs["five_minute_evidence"]=five_minute
    report=evaluate_mark(primary,peer,fine,stamp,adaptive_entry=adaptive_entry,**kwargs)
    if capture is not None:
        capture(primary, report)
    return {"symbol":"XAUTUSD","signal_source":MARK_SOURCE,"as_of":stamp,
            "execution_eligible":False,"mark_report":report,
            "feed_health":health,"peer_feed_health":peer_health}
