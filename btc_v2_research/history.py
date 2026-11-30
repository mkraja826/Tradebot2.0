"""Fetch public Delta India history only. Save the raw inputs for repeatable replay."""
import argparse
import hashlib
import json
from datetime import date,datetime,time,timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen
from btc_v2_research.technicals import Bar

KINDS={"trade":"BTCUSD","mark":"MARK:BTCUSD","funding":"FUNDING:BTCUSD","oi":"OI:BTCUSD"}

def download(start,end,output):
    first,last=[int(datetime.combine(d,time.min,timezone.utc).timestamp()) for d in (start,end)]
    if first > last:
        raise ValueError("invalid interval")
    if end>=datetime.now(timezone.utc).date():
        raise ValueError("only completed UTC days permitted")
    payload={}
    for name,symbol in KINDS.items():
        rows={}
        for cursor in range(first,last+1,1000*86400):
            stop=min(last,cursor+999*86400)
            query=urlencode(dict(symbol=symbol,resolution="1d",start=cursor,end=stop))
            url="https://api.india.delta.exchange/v2/history/candles?"+query
            with urlopen(url,timeout=30) as response:
                raw=response.read(2_000_001)
            if len(raw)>2_000_000:
                raise ValueError("oversize response")
            doc=json.loads(raw)
            if doc.get("success") is not True:
                raise ValueError("invalid provider response")
            for row in doc["result"]:
                stamp=row["time"]
                if not cursor<=stamp<=stop or stamp%86400 or stamp in rows:
                    raise ValueError("unexpected or duplicate timestamp")
                rows[stamp]=row
        payload[name]=[rows[k] for k in sorted(rows)]
    encoded=json.dumps(payload,sort_keys=True,separators=(",",":")).encode()
    output.write_bytes(encoded)
    return hashlib.sha256(encoded).hexdigest()

def unpack(payload):
    days={}
    for name in KINDS:
        rows={}
        for r in payload[name]:
            day=datetime.fromtimestamp(r["time"],timezone.utc).date()
            if day in rows:
                raise ValueError("duplicate day")
            rows[day]=r
        days[name]=rows
    return days

def candles(rows):
    return [Bar(d,*(float(r[k]) for k in ("open","high","low","close","volume")))
            for d,r in sorted(rows.items())]

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("start",type=date.fromisoformat)
    p.add_argument("end",type=date.fromisoformat)
    p.add_argument("output",type=Path)
    a=p.parse_args()
    print(download(a.start,a.end,a.output))
