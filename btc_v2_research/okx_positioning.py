"""Account positioning is not position-size-weighted exposure."""
import json
import math
import time
from urllib.request import Request, urlopen

URL = "https://www.okx.com/api/v5/rubik/stat/contracts/long-short-account-ratio?ccy=BTC&period=5m"

def parse(payload, received):
    if payload.get("code") != "0":
        raise ValueError("positioning_api_error")
    rows=[]
    for stamp, ratio in payload["data"]:
        stamp=int(stamp)/1000
        ratio=float(ratio)
        if math.isfinite(ratio) and ratio>0 and 0<=received-stamp<=900:
            rows.append((stamp,ratio))
    if not rows:
        return None
    stamp,ratio=max(rows)
    return dict(provider="okx_public", event_time=stamp, available_at=received,
                long_short_account_ratio=ratio, long_account_fraction=ratio/(1+ratio),
                position_size_weighted=False, exchange_completeness_verified=False)

def fetch():
    request=Request(URL,headers={"User-Agent":"RecoverTrading/1.0","Accept":"application/json"})
    with urlopen(request,timeout=5) as response:
        raw=response.read(65537)
    if len(raw)>65536:
        raise ValueError("response_bound")
    return parse(json.loads(raw),time.time())
