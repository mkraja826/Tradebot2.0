"""Descriptive liquidation metrics, not entry signals."""
import math

def analyze(events, now, bucket_usdt=100):
    if not math.isfinite(bucket_usdt) or bucket_usdt<=0:
        raise ValueError("invalid bucket")
    recent=[]
    baseline=[]
    for e in events:
        age=now-e["event_timestamp_ms"]/1000
        if 0<=age<60:
            recent.append(e)
        elif 60<=age<360:
            baseline.append(e)
    clusters={}
    sides={"Buy":0.0,"Sell":0.0}
    for e in recent:
        side=e["reported_side"]
        value=e["estimated_notional_usdt"]
        level=math.floor(e["bankruptcy_price"]/bucket_usdt)*bucket_usdt
        key=(level,side)
        item=clusters.setdefault(key,{"price_lower":level,"price_upper":level+bucket_usdt,"reported_side":side,"count":0,"notional_usdt":0.0})
        item["count"]+=1
        item["notional_usdt"]+=value
        sides[side]+=value
    total=sum(sides.values())
    baseline_per_minute=sum(e["estimated_notional_usdt"] for e in baseline)/5
    return {"clusters":sorted(clusters.values(),key=lambda x:x["notional_usdt"],reverse=True)[:20],
            "recent_notional_usdt":total,"baseline_observed_per_minute_usdt":baseline_per_minute,
            "observed_intensity_ratio":total/baseline_per_minute if baseline_per_minute>0 else None,
            "reported_side_imbalance":(sides["Buy"]-sides["Sell"])/total if total>0 else None,
            "coverage":"unverified","price_basis":"bankruptcy_price","baseline_seconds":300}
