"""Public historical trade flow proxy; Binance USDT perpetual, not Delta execution."""
import csv
import io
import zipfile
from datetime import date
from urllib.request import urlopen
from collections import defaultdict
import math

def fetch_day(day):
    day=date.fromisoformat(day).isoformat()
    url=f"https://data.binance.vision/data/futures/um/daily/aggTrades/BTCUSDT/BTCUSDT-aggTrades-{day}.zip"
    with urlopen(url,timeout=60) as r:
        raw=r.read(64*1024*1024+1)
    if len(raw)>64*1024*1024:
        raise ValueError("compressed size limit")
    return aggregate(raw)

def aggregate(raw):
    buckets=defaultdict(lambda:[0.,0.,0])
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        entries=z.infolist()
        if len(entries)!=1 or entries[0].file_size>512*1024*1024:
            raise ValueError("archive size or layout")
        with z.open(entries[0]) as f:
            last=None
            for i,row in enumerate(csv.reader(io.TextIOWrapper(f,encoding="utf-8"))):
                if i==0 and row[0]=="agg_trade_id":
                    continue
                ident=int(row[0]); p=float(row[1]); q=float(row[2]); stamp=int(row[5])
                maker=row[6].lower()
                if last is not None and ident!=last+1:
                    raise ValueError("aggregate trade sequence gap")
                if not math.isfinite(p*q) or min(p,q)<=0 or maker not in ("true","false") or not 10**12<=stamp<10**13:
                    raise ValueError("invalid aggregate trade")
                last=ident
                end=(stamp//30000+1)*30
                b=buckets[end]
                b[0]+=p*q*(-1 if maker=="true" else 1)
                b[1]+=p*q
                b[2]+=1
    return [{"bucket_end":t,"available_at":t,"delta_ratio":v[0]/v[1],"notional_usdt":v[1],"aggregate_count":v[2],"coverage_verified":False,"source":"binance_um_archive","availability_basis":"modeled_bucket_close"} for t,v in sorted(buckets.items())]
