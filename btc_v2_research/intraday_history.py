"""Independent intraday research inputs; timestamps are UTC bar opens."""
import argparse
import hashlib
import json
import math
import time
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

RESOLUTIONS={"5m":300,"15m":900,"1h":3600}

def validate(rows,start,end,step):
    seen={}
    for row in rows:
        stamp=row["time"]
        if type(stamp) is not int or stamp%step or not start<=stamp<end or stamp in seen:
            raise ValueError("invalid or duplicate timestamp")
        o,h,l,c=(float(row[k]) for k in ("open","high","low","close"))
        if not all(math.isfinite(v) and v>0 for v in (o,h,l,c)) or not l<=min(o,c)<=max(o,c)<=h:
            raise ValueError("invalid OHLC")
        seen[stamp]=row
    missing=set(range(start,end,step))-seen.keys()
    if missing:
        raise ValueError(f"missing {len(missing)} candles; first {min(missing)}")
    return [seen[t] for t in sorted(seen)]

def fetch(symbol,resolution,start,end):
    url="https://api.india.delta.exchange/v2/history/candles?"+urlencode(dict(symbol=symbol,resolution=resolution,start=start,end=end))
    with urlopen(url,timeout=30) as response:
        raw=response.read(2000001)
    if len(raw)>2000000:
        raise ValueError("oversize response")
    doc=json.loads(raw)
    if doc.get("success") is not True:
        raise ValueError("provider failure")
    return doc["result"]

def download(start,end,resolution,output,fetcher=fetch,pause=time.sleep):
    step=RESOLUTIONS[resolution]
    if start>=end or start%step or end%step or end>int(time.time())//step*step:
        raise ValueError("require aligned completed interval")
    if end-start>366*86400:
        raise ValueError("maximum one year per file")
    data={}
    for name,symbol in (("trade","BTCUSD"),("mark","MARK:BTCUSD")):
        rows=[]
        for cursor in range(start,end,1000*step):
            stop=min(end,cursor+1000*step)
            rows.extend(validate(fetcher(symbol,resolution,cursor,stop-step),cursor,stop,step))
            pause(.25)
        data[name]=rows
    payload={"source":"Delta India public candles","resolution":resolution,"start":start,"end_exclusive":end,"data":data}
    raw=json.dumps(payload,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
    with Path(output).open("xb") as fp:
        fp.write(raw)
    return hashlib.sha256(raw).hexdigest()

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("start",type=int)
    p.add_argument("end",type=int)
    p.add_argument("resolution",choices=RESOLUTIONS)
    p.add_argument("output",type=Path)
    a=p.parse_args()
    print(download(a.start,a.end,a.resolution,a.output))
