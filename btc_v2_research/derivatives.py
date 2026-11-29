"""Research-only derivatives adapters. Missing fields remain missing."""
import math
from btc_v2_research.public_probe import validate

def number(value, positive=False):
    if value is None or isinstance(value,bool):
        return None
    try:
        result=float(value)
        return result if math.isfinite(result) and (not positive or result>0) else None
    except (ValueError,TypeError,OverflowError):
        return None

def normalize(provider, payload):
    validate(provider,payload)
    if provider=="bybit":
        row=payload["result"]["list"][0]
        mark,index,funding,oi,unit=(row.get("markPrice"),row.get("indexPrice"),row.get("fundingRate"),row.get("openInterest"),"BTC")
    elif provider=="deribit":
        row=payload["result"]
        mark,index,funding,oi,unit=(row.get("mark_price"),row.get("index_price"),row.get("funding_8h"),row.get("open_interest"),"USD")
    else:
        raise ValueError("unsupported derivatives adapter")
    mark,index=number(mark,True),number(index,True)
    oi=number(oi)
    if oi is not None and oi<0:
        oi=None
    return {"provider":provider,"mark_price":mark,"index_price":index,
            "funding_rate":number(funding),"funding_kind":"8h" if provider=="deribit" else "provider_interval_unverified",
            "open_interest":oi,"open_interest_unit":unit,
            "premium_bps":(mark/index-1)*10000 if mark is not None and index is not None else None}

def oi_change(previous,current):
    if any(previous.get(k)!=current.get(k) for k in ("provider","open_interest_unit")):
        return None
    before,after=previous.get("open_interest"),current.get("open_interest")
    if before is None or after is None or before<=0:
        return None
    return (after/before-1)*100
