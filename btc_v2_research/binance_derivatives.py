"""Binance USD-M research adapters; no private API."""
from btc_v2_research.derivatives import number

BASE="https://fapi.binance.com"
ENDPOINTS={
    "premium":BASE+"/fapi/v1/premiumIndex?symbol=BTCUSDT",
    "oi":BASE+"/fapi/v1/openInterest?symbol=BTCUSDT",
    "positioning":BASE+"/futures/data/globalLongShortAccountRatio?symbol=BTCUSDT&period=5m&limit=1",
}

def normalize(kind,payload):
    if kind not in ENDPOINTS:
        raise ValueError("unknown endpoint")
    row=payload[0] if kind=="positioning" and isinstance(payload,list) and payload else payload
    if not isinstance(row,dict) or row.get("symbol")!="BTCUSDT":
        raise ValueError("invalid symbol or response")
    timestamp=number(row.get("timestamp" if kind=="positioning" else "time"),True)
    result={"provider":"binance","symbol":"BTCUSDT","source_timestamp_ms":timestamp}
    if kind=="premium":
        mark,index=number(row.get("markPrice"),True),number(row.get("indexPrice"),True)
        result.update(mark_price=mark,index_price=index,funding_rate=number(row.get("lastFundingRate")),
                      funding_kind="last_reported",premium_bps=(mark/index-1)*10000 if mark and index else None)
    elif kind=="oi":
        oi=number(row.get("openInterest"))
        result.update(open_interest=oi if oi is not None and oi>=0 else None,open_interest_unit="BTC")
    else:
        ratio=number(row.get("longShortRatio"),True)
        result.update(long_short_account_ratio=ratio,period_seconds=300,positioning_kind="account_count_not_notional")
    return result

def collect(opener=None):
    import json
    import urllib.request
    from concurrent.futures import ThreadPoolExecutor
    from btc_v2_research.public_probe import NoRedirect
    def fetch(kind):
        try:
            client=opener or urllib.request.build_opener(NoRedirect())
            req=urllib.request.Request(ENDPOINTS[kind],headers={"User-Agent":"RecoverBTCResearch/1.0","Accept":"application/json"})
            with client.open(req,timeout=8) as response:
                raw=response.read(262145)
            if len(raw)>262144:
                raise ValueError("response exceeds limit")
            row=normalize(kind,json.loads(raw))
            primary={"oi":"open_interest","premium":"funding_rate","positioning":"long_short_account_ratio"}[kind]
            if row[primary] is None:
                raise ValueError("required observation missing")
            from time import time
            stamp=row["source_timestamp_ms"]
            age=None if stamp is None else time()-stamp/1000
            row["age_seconds"]=age
            row["freshness"]=("unverified" if age is None else "future" if age < -5 else
                              "recent" if age <= (600 if kind=="positioning" else 60) else "stale")
            return kind,{"status":"schema_valid","data":row}
        except (OSError,ValueError,TypeError,KeyError,IndexError,OverflowError) as exc:
            return kind,{"status":"failed","error":type(exc).__name__}
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(pool.map(fetch,ENDPOINTS))
