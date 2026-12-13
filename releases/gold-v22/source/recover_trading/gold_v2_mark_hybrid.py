"""Dedicated mark-price hybrid research collection. No credentials or orders."""
from .gold_v2_mark_reference import collect_mark
from .gold_v2_mark_aggregation import collect as collect_exact
from .gold_v2_mark_model import evaluate_mark
from .gold_v2_engine import quality
from .gold_v2_feed_diagnostics import anomalies
from .gold_v2_hybrid import MARK_SOURCE
from concurrent.futures import ThreadPoolExecutor
from collections import OrderedDict
from threading import Lock
from time import monotonic

# Bounded, process-local proof cache. Native candle and preceding candle
# identities are part of each key; a revised candle cannot reuse old proof.
# The model rechecks exact aggregation and every cross-feed tolerance.
class FiveMinuteEvidence:
    def __init__(self, *, clock=monotonic):
        self.clock=clock
        self.cache=OrderedDict()
        self.sources=None
        self.cursor=None
        self.lock=Lock()

    def collect(self, primary, peer, stamp, reference, demo, ref_reader, demo_reader):
        if (quality(primary,300,stamp)!="historical_extreme_range_unverified"
                or quality(peer,300,stamp) not in ("observed","historical_extreme_range_unverified")):
            return {}
        flags=anomalies(primary)
        if not flags or any(f["close_timestamp"]==primary[-1].ts for f in flags):
            return {}
        left={b.ts:i for i,b in enumerate(primary)}
        right={b.ts:i for i,b in enumerate(peer)}
        keys={}
        for f in flags:
            t=f["close_timestamp"];i=left[t];j=right.get(t)
            if i>0 and j is not None and j>0:
                keys[t]=(primary[i-1],primary[i],peer[j-1],peer[j])
        with self.lock:
            if self.sources is None or self.sources[0] is not reference or self.sources[1] is not demo:
                self.cache.clear()
                self.cursor=None
                self.sources=(reference,demo)
            now=self.clock()
            active=set(keys.values())
            for key,(at,_) in list(self.cache.items()):
                if key not in active or now-at>=300:
                    del self.cache[key]
            missing=sorted(t for t,key in keys.items() if key not in self.cache)
            if self.cursor is not None:
                missing=[t for t in missing if t>self.cursor]+[t for t in missing if t<=self.cursor]
            batch=missing[:4]  # At most eight extra public GETs per scan.
            if batch:
                self.cursor=batch[-1]
                with ThreadPoolExecutor(max_workers=4) as pool:
                    pending={t:(pool.submit(collect_exact,ref_reader,"1m",60,t,5),
                                pool.submit(collect_exact,demo_reader,"1m",60,t,5))
                             for t in batch}
                    for t,(a,b) in pending.items():
                        try:
                            proof=(tuple(a.result()),tuple(b.result()))
                            self.cache[keys[t]]=(self.clock(),proof)
                        except Exception:
                            # Missing evidence remains missing. Rotation prevents
                            # one failed fetch from starving the remaining flags.
                            pass
                while len(self.cache)>250:
                    self.cache.popitem(last=False)
            now=self.clock()
            return {t:self.cache[key][1] for t,key in keys.items()
                    if key in self.cache and now-self.cache[key][0]<300}

_FIVE_MINUTE_EVIDENCE=FiveMinuteEvidence()

def observe_mark(demo,reference,stamp,*,capture=None,adaptive_entry=False,v22_shadow=False,strategy_policy=None,v22_entries=False):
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
    five_minute=_FIVE_MINUTE_EVIDENCE.collect(primary.get(300,[]),peer.get(300,[]),stamp,
        reference,demo,ref_reader,demo_reader)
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

    Existing corroborated market validation must already pass. Modes are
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
