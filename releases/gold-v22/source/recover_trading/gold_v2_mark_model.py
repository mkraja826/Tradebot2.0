"""Corroborated mark-price volatility research; strict engine remains unchanged."""
from .gold_v2_engine import quality,features,ema,FRAMES
from .gold_v2_mark_aggregation import aggregate
from .gold_v2_feed_diagnostics import anomalies

from .gold_v2_mark_patterns import patterns

VERSION="gold-v2-mark-model.2"
def corroborate(primary,other,fine,*,seconds,as_of):
    strict=quality(primary,seconds,as_of)
    out={"strict_quality":strict,"status":strict,"corroborated":[],"unverified":[]}
    if primary and any(x["close_timestamp"]==primary[-1].ts for x in anomalies(primary)):
        return dict(out,status="current_true_range_unverified")
    if strict=="observed":return out
    # Only historical range flags qualify; never bypass invalid data or a current shock.
    if strict!="historical_extreme_range_unverified":return out
    if quality(other,seconds,as_of) not in ("observed","historical_extreme_range_unverified"):
        return out
    derived={b.ts:b for b in aggregate(fine,seconds)}
    peers={b.ts:b for b in other}
    other_flags={x["close_timestamp"] for x in anomalies(other)}
    historical=[x for x in anomalies(primary) if x["close_timestamp"]!=primary[-1].ts]
    for item in historical:
        t=item["close_timestamp"]
        b=next(b for b in primary if b.ts==t)
        a=derived.get(t);p=peers.get(t)
        exact=a is not None and all(getattr(a,k)==getattr(b,k) for k in ("o","h","l","c"))
        # Shared feed evidence is not independent. Require similar range and price
        # as well as matching anomaly timestamps. Tolerances are research hypotheses.
        similar=p is not None and p.h>p.l and .8<=(b.h-b.l)/(p.h-p.l)<=1.25 and abs(b.c/p.c-1)<=.005
        (out["corroborated"] if exact and similar and t in other_flags else out["unverified"]).append(t)
    if historical and not out["unverified"]:
        out["status"]="historical_volatility_corroborated"
    return out

def corroborate_hourly(primary,peer,evidence,as_of):
    strict=quality(primary,3600,as_of)
    out={"strict_quality":strict,"status":strict,"corroborated":[],"unverified":[],"evidence":[]}
    if primary and any(x["close_timestamp"]==primary[-1].ts for x in anomalies(primary)):
        return dict(out,status="current_true_range_unverified")
    if strict!="historical_extreme_range_unverified":return out
    if quality(peer,3600,as_of) not in ("observed","historical_extreme_range_unverified"):
        return out
    peer_idx={b.ts:i for i,b in enumerate(peer)}
    primary_idx={b.ts:i for i,b in enumerate(primary)}
    for flag in anomalies(primary):
        t=flag["close_timestamp"];i=primary_idx[t];j=peer_idx.get(t)
        proof=evidence.get(t,())
        ok=False
        if i>0 and j is not None and j>0 and len(proof)==2:
            b,p=primary[i],peer[j];a,q=primary[i-1],peer[j-1]
            try:
                def exact(rows,native):
                    if len(rows)!=12 or rows[0].ts!=t-3300 or rows[-1].ts!=t:return False
                    return aggregate(rows,3600)==[native]
                r1=max(b.h-b.l,abs(b.h-a.c),abs(b.l-a.c))/a.c
                r2=max(p.h-p.l,abs(p.h-q.c),abs(p.l-q.c))/q.c
                ret1=b.c/a.c-1;ret2=p.c/q.c-1
                drift=abs((b.c/p.c)/(a.c/q.c)-1)
                ok=(exact(proof[0],b) and exact(proof[1],p) and r2>0
                    and .8<=r1/r2<=1.25 and ret1*ret2>=0
                    and abs(ret1-ret2)<=.001 and drift<=.001
                    and abs(b.c/p.c-1)<=.02 and abs(a.c/q.c-1)<=.02)
            except (ValueError,ZeroDivisionError,IndexError,TypeError):
                ok=False
        out["evidence"].append({"close_timestamp":t,"verified":ok,
                               "true_range_ratio":flag["ratio"]})
        out["corroborated" if ok else "unverified"].append(t)
    if out["corroborated"] and not out["unverified"]:
        out["status"]="historical_volatility_corroborated"
    return out

def corroborate_five_minute(primary,peer,evidence,as_of):
    strict=quality(primary,300,as_of)
    out={"strict_quality":strict,"status":strict,"corroborated":[],"unverified":[],"evidence":[]}
    if primary and any(x["close_timestamp"]==primary[-1].ts for x in anomalies(primary)):
        return dict(out,status="current_true_range_unverified")
    if strict!="historical_extreme_range_unverified":return out
    if quality(peer,300,as_of) not in ("observed","historical_extreme_range_unverified"):
        return out
    if not 0<len(anomalies(primary))<=4:return out
    peer_flags={x["close_timestamp"] for x in anomalies(peer)}
    peer_idx={b.ts:i for i,b in enumerate(peer)}
    primary_idx={b.ts:i for i,b in enumerate(primary)}
    for flag in anomalies(primary):
        t=flag["close_timestamp"];i=primary_idx[t];j=peer_idx.get(t)
        proof=evidence.get(t,())
        ok=False
        if i>0 and j is not None and j>0 and t in peer_flags and len(proof)==2:
            b,p=primary[i],peer[j];a,q=primary[i-1],peer[j-1]
            try:
                def exact(rows,native):
                    from math import isfinite
                    if len(rows)!=5 or [v.ts for v in rows]!=list(range(t-240,t+1,60)):return False
                    if any(not all(isfinite(x) for x in (v.o,v.h,v.l,v.c,v.volume))
                           or not 0<v.l<=min(v.o,v.c)<=max(v.o,v.c)<=v.h or v.volume<0 for v in rows):return False
                    return (rows[0].o,max(v.h for v in rows),min(v.l for v in rows),rows[-1].c)==(native.o,native.h,native.l,native.c)
                r1=max(b.h-b.l,abs(b.h-a.c),abs(b.l-a.c))/a.c
                r2=max(p.h-p.l,abs(p.h-q.c),abs(p.l-q.c))/q.c
                ret1=b.c/a.c-1;ret2=p.c/q.c-1
                drift=abs((b.c/p.c)/(a.c/q.c)-1)
                ok=(exact(proof[0],b) and exact(proof[1],p) and r2>0
                    and .8<=r1/r2<=1.25 and ret1*ret2>=0
                    and abs(ret1-ret2)<=.001 and drift<=.001
                    and abs(b.c/p.c-1)<=.02 and abs(a.c/q.c-1)<=.02)
            except (ValueError,ZeroDivisionError,IndexError,TypeError):
                ok=False
        out["evidence"].append({"close_timestamp":t,"verified":ok,
                               "true_range_ratio":flag["ratio"]})
        out["corroborated" if ok else "unverified"].append(t)
    if out["corroborated"] and not out["unverified"]:
        out["status"]="historical_volatility_corroborated"
    return out

# For the Gold V2.2 entry observation only. Structural input failures
# remain distinct from market behaviour. Existing management and legacy
# research continue using their original quality policy.
def entry_observation_quality(bars,peer,seconds,as_of):
    strict=quality(bars,seconds,as_of)
    advisory={"historical_extreme_range_unverified","extreme_range_unverified",
              "flat_or_invalid_baseline"}
    valid=strict=="observed" or strict in advisory
    flags=anomalies(bars) if valid else []
    warnings=[]
    if strict in advisory:warnings.append(strict)
    if flags and flags[-1]["close_timestamp"]==bars[-1].ts:
        warnings.append("current_true_range_unverified")
    peer_status=quality(peer,seconds,as_of)
    return dict(strict_quality=strict,status="observed" if valid else strict,
        volatility_warnings=warnings,volatility_anomalies=flags,
        peer_quality=peer_status,corroborated=[],unverified=[],
        evidence=[],policy="volatility_advisory_only")

def evaluate_mark(primary,peer,fine,as_of,*,adaptive_entry=False,hourly_evidence=None,five_minute_evidence=None,volatility_advisory=False):
    """Closed mark-bar research; advisory volatility opt-in is scoped to V2.2 entry observation."""
    out={"version":VERSION,"symbol":"XAUTUSD","signal_source":"corroborated_production_mark",
        "execution_eligible":False,"execution_effect":"none","as_of":as_of,"candidates":[]}
    quality_map={}
    for sec in FRAMES:
        b=primary.get(sec,[])
        if volatility_advisory:
            quality_map[str(sec)]=entry_observation_quality(b,peer.get(sec,[]),sec,as_of)
        elif sec==900:
            quality_map[str(sec)]=corroborate(b,peer.get(sec,[]),fine,seconds=sec,as_of=as_of)
        elif sec==3600:
            quality_map[str(sec)]=corroborate_hourly(b,peer.get(sec,[]),hourly_evidence or {},as_of)
        else:
            quality_map[str(sec)]=corroborate_five_minute(b,peer.get(sec,[]),five_minute_evidence or {},as_of)
    out["data_quality"]=quality_map
    if volatility_advisory:
        out["volatility_policy"]="advisory_only"
        out["volatility_warnings"]={k:v["volatility_warnings"] for k,v in quality_map.items()
                                    if v["volatility_warnings"]}
    if any(x["status"] not in ("observed","historical_volatility_corroborated") for x in quality_map.values()):
        return dict(out,status="data_unusable")
    f={s:features(primary[s]) for s in FRAMES}
    if any(x["atr"]<=0 for x in f.values()):return dict(out,status="zero_atr")
    b=primary[300];last,prior=b[-1],b[-2]
    e9,e21,_,_=f[300]["ema"];a=f[300]["atr"]
    prev9=ema([x.c for x in b[:-1]],9)
    side=f[3600]["direction"]
    signals=[]
    for direction in ((1,-1) if adaptive_entry else (side,)):
        if direction and (adaptive_entry or f[900]["direction"]==direction) and f[900]["separation_atr"]>=.5:
            if direction*(prior.c-prev9)<=0 and direction*(last.c-e9)>0 and direction*(e9-e21)>0:
                signals.append(("mark_trend_pullback",direction))
            hi=max(x.h for x in b[-21:-1]);lo=min(x.l for x in b[-21:-1])
            level=hi if direction==1 else lo
            if direction*(last.c-level)>.15*a and f[300]["adx"] is not None and f[300]["adx"]>=25:
                signals.append(("mark_structure_breakout",direction))
    signals.extend(patterns(b,f[300],higher=f[3600]['direction'],mid=f[900]['direction'],atr=a,
                            soft_alignment=adaptive_entry))
    for family,s in signals:
        out["candidates"].append({"family":family,"direction":"LONG" if s==1 else "SHORT",
            "atr":a,"reference_close":last.c,"stop_distance_atr_hypothesis":1.5,
            "target_distance_atr_hypothesis":3.0})
    report=dict(out,status="observed",features=f,conflicting_directions=len({s for _,s in signals})>1,
                corroboration=("peer_diagnostics_only" if volatility_advisory else
                               "same_exchange_environments_not_independent"))
    if adaptive_entry:
        from .gold_v21_scoring import VERSION as POLICY,score
        report.update(entry_policy=POLICY,macro_context="missing")
        report["entry_scoring"]=score(report)
    return report
