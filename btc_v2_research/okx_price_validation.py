"""Independent BTC spot reference; never used as broker fill evidence."""
import json
import math
import time
from statistics import median
from urllib.request import urlopen, Request
from concurrent.futures import ThreadPoolExecutor

ENDPOINTS = {
    "coinbase": "https://api.exchange.coinbase.com/products/BTC-USD/ticker",
    "kraken": "https://api.kraken.com/0/public/Ticker?pair=XBTUSD",
}

def parse(source, payload):
    if source == "coinbase":
        if payload.get("message"):
            raise ValueError("coinbase_error")
        bid, ask = float(payload["bid"]), float(payload["ask"])
    elif source == "kraken":
        if payload["error"] or len(payload["result"]) != 1:
            raise ValueError("kraken_error")
        row = next(iter(payload["result"].values()))
        bid, ask = float(row["b"][0]), float(row["a"][0])
    else:
        raise ValueError("unknown_source")
    if not all(math.isfinite(v) and v>0 for v in (bid,ask)) or bid>ask:
        raise ValueError("invalid_quote")
    return (bid+ask)/2

def fetch(source):
    start=time.monotonic()
    req=Request(ENDPOINTS[source],headers={"User-Agent":"RecoverTrading/1.0","Accept":"application/json"})
    with urlopen(req,timeout=5) as response:
        raw=response.read(65537)
    if len(raw)>65536 or time.monotonic()-start>6:
        raise ValueError("response_bound")
    return dict(source=source,price=parse(source,json.loads(raw)),
                received_at=time.time(),quote_currency="USD",
                exchange_event_time_verified=False)

def collect():
    quotes=[]
    errors={}
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures={s:pool.submit(fetch,s) for s in ENDPOINTS}
        for source,future in futures.items():
            try:
                quotes.append(future.result())
            except Exception as exc:
                errors[source]=type(exc).__name__
    return quotes,errors

def reference(quotes,now,max_age=15,max_spread_bps=30):
    valid={}
    for q in quotes:
        if q["source"] not in ENDPOINTS or q["quote_currency"]!="USD":
            continue
        if 0<=now-q["received_at"]<=max_age and math.isfinite(q["price"]) and q["price"]>0:
            valid[q["source"]]=q["price"]
    if len(valid)<2:
        return dict(status="insufficient_sources",reference_usd=None)
    center=median(valid.values())
    spread=(max(valid.values())-min(valid.values()))/center*10000
    return dict(status="agree" if spread<=max_spread_bps else "disagreement",
                reference_usd=center if spread<=max_spread_bps else None,
                spread_bps=spread,sources=valid,exchange_event_time_verified=False)
