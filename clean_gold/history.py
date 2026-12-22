"""Import offline historical OHLC CSV files with explicit UTC timestamps."""
import csv
from datetime import datetime,timedelta,timezone
from math import isfinite
from .backtest import Bar
from .indicators import Candle

MINUTES={"1m":1,"5m":5,"15m":15,"1h":60,"4h":240}

def load_bars(path,frame):
    duration=timedelta(minutes=MINUTES[frame])
    rows=[]
    with open(path,newline="",encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            t=datetime.fromisoformat(row["open_time"].replace("Z","+00:00"))
            if t.tzinfo is None: raise ValueError("Explicit timestamp offset required")
            t=t.astimezone(timezone.utc)
            o,h,l,c=(float(row[k]) for k in ("open","high","low","close"))
            if not all(isfinite(x) and x>0 for x in (o,h,l,c)) or not l<=min(o,c)<=max(o,c)<=h:
                raise ValueError("Invalid OHLC")
            rows.append(Bar(t,t+duration,o,h,l,c))
    rows.sort(key=lambda b:b.open_time)
    if any(a.close_time>b.open_time for a,b in zip(rows,rows[1:])):
        raise ValueError("Duplicate or overlapping bars")
    return rows

def load_frames(paths):
    return {f:[Candle(b.close_time,b.high,b.low,b.close) for b in load_bars(paths[f],f)]
            for f in ("15m","1h","4h")}
