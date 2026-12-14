"""Dedicated mark-price hybrid research collection. No credentials or orders."""
from .gold_v2_mark_reference import collect_mark
from .gold_v2_mark_aggregation import collect as collect_exact
from .gold_v2_mark_model import evaluate_mark
from .gold_v2_engine import quality
from .gold_v2_feed_diagnostics import anomalies
from .gold_v2_hybrid import MARK_SOURCE
from concurrent.futures import ThreadPoolExecutor

def observe_mark(demo,reference,stamp,*,capture=None,adaptive_entry=False,v22_shadow=False,strategy_policy=None,v22_entries=False):
    def ref_reader(params):return reference.get("/v2/history/candles",params)
    def demo_reader(params):return demo._request("GET","/v2/history/candles",params=params)["result"]
    if v22_entries:
        # The entry scan uses native closed primary candles and records peer
        # diagnostics. Optional historical proof collection must not delay it.
        # Existing quote, account and management checks are untouched.
        with ThreadPoolExecutor(max_workers=2) as pool:
            a=pool.submit(collect_mark,ref_reader,stamp)
            b=pool.submit(collect_mark,demo_reader,stamp)
            primary,health=a.result()
            peer,peer_health=b.result()
        report=evaluate_mark(primary,peer,[],stamp,adaptive_entry=adaptive_entry,
                             volatility_advisory=True)
    else:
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
    if v22_shadow or (v22_entries and report["status"]=="observed"):
        # Explicit research-worker opt-in. The execution loop does not enable
        # this collection or wait on additional analytics/network requests.
        try:
            from research.gold_v22.shadow_pipeline import evaluate
            from research.gold_v22.signal_hypotheses import Bar as ResearchBar
            from .gold_v2_entry_hours import orb_session
            from tradebot.market_data_v3 import normalize
            volume=None
            try:
                end=stamp//300*300;start=stamp//86400*86400;count=(end-start)//300
                if 21<=count<=288:
                    raw=demo_reader(dict(symbol="XAUTUSD",resolution="5m",start=start,end=end))
                    rows=normalize(raw,"5m",as_of=stamp,count=count)
                    volume=dict(symbol="XAUTUSD",environment="demo",price_basis="traded",
                        source="Delta India Demo GET /v2/history/candles XAUTUSD",
                        bars=[ResearchBar(r['time']+300,r['open'],r['high'],r['low'],r['close'],r['volume']) for r in rows])
            except Exception:pass  # Missing volume affects VWAP observation only.
            report['v22_shadow']=evaluate(primary,stamp,trade_volume=volume,
                session=orb_session(stamp),policy=strategy_policy)
            if v22_entries:
                append_v22_candidates(report,report['v22_shadow'],primary[300][-1].c)
        except Exception:
            report['v22_shadow']={"status":"unavailable","execution_effect":"none"}
    if capture is not None:
        capture(primary, report)
    return {"symbol":"XAUTUSD","signal_source":MARK_SOURCE,"as_of":stamp,
            "execution_eligible":False,"mark_report":report,
            "feed_health":health,"peer_feed_health":peer_health}


def append_v22_candidates(report, observations, mark_close):
    """Route existing closed-bar hypotheses through the shared mark entry path.

    Existing entry observation must have usable primary data. Modes are
    applied under the controller's existing policy lock before scoring.
    The research observations stay non-executable and separately reported.
    """
    from .gold_v22_entry_policy import NEW
    from .gold_v21_scoring import score
    if report.get('status') != 'observed':
        return
    fast = report['features'].get(300, report['features'].get('300'))
    atr = fast['atr']
    for signal in observations.get('signals', []):
        if (signal.get('family') in NEW and signal.get('status') == 'candidate'
                and signal.get('direction') in ('LONG', 'SHORT')):
            report['candidates'].append(dict(family=signal['family'],
                direction=signal['direction'], atr=atr,
                reference_close=mark_close,
                strategy_evidence=signal['evidence'],
                stop_distance_atr_hypothesis=1.5,target_distance_atr_hypothesis=3.0))
    report['conflicting_directions'] = len({c['direction'] for c in report['candidates']}) > 1
    if 'entry_policy' in report:
        report['entry_scoring'] = score(report)
