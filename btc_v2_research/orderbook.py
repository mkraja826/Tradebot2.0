"""Descriptive order book metrics, not execution signals."""
import math

def levels(raw, reverse):
    out=[]
    seen=set()
    for row in raw:
        price,size=map(float,row[:2])
        if not math.isfinite(price) or not math.isfinite(size) or price<=0 or size<=0 or price in seen:
            raise ValueError("invalid or duplicate level")
        seen.add(price)
        out.append((price,size))
    if not out or out!=sorted(out,reverse=reverse):
        raise ValueError("empty or unordered book")
    return out

def analyze(bids,asks):
    bids,asks=levels(bids,True),levels(asks,False)
    bid,bq=bids[0]
    ask,aq=asks[0]
    if bid>=ask:
        raise ValueError("crossed or locked book")
    mid=(bid+ask)/2
    depth={}
    for band in (10,25,50):
        b=sum(p*q for p,q in bids if (mid-p)/mid*10000<=band)
        a=sum(p*q for p,q in asks if (p-mid)/mid*10000<=band)
        depth[str(band)]={"bid_notional":b,"ask_notional":a,"imbalance":(b-a)/(b+a) if b+a else None,
                          "band_covered":(mid-bids[-1][0])/mid*10000>=band and (asks[-1][0]-mid)/mid*10000>=band}
    return {"mid":mid,"spread_bps":(ask-bid)/mid*10000,
            "microprice":(ask*bq+bid*aq)/(bq+aq),"depth":depth,
            "largest_displayed_bid":max(bids,key=lambda x:x[0]*x[1]),
            "largest_displayed_ask":max(asks,key=lambda x:x[0]*x[1]),
            "coverage":"snapshot_only"}

def bybit_snapshot(payload):
    if payload.get("retCode")!=0 or payload["result"]["s"]!="BTCUSDT":
        raise ValueError("invalid provider or symbol")
    row=payload["result"]
    return {"provider":"bybit","symbol":"BTCUSDT","quote_currency":"USDT",
            "source_timestamp_ms":row.get("cts"),**analyze(row["b"],row["a"])}
