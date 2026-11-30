"""Historical cross-venue research proxies; publication latency remains unverified."""
import csv
import io
import math
import zipfile
from datetime import date,datetime,timezone
from urllib.request import urlopen

ROOT="https://data.binance.vision/data/futures/um"

def archive_rows(url):
    with urlopen(url,timeout=60) as response:
        raw=response.read(16*1024*1024+1)
    if len(raw)>16*1024*1024:
        raise ValueError("archive exceeds limit")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        entries=z.infolist()
        if len(entries)!=1 or entries[0].file_size>128*1024*1024:
            raise ValueError("invalid archive layout")
        with z.open(entries[0]) as f:
            return list(csv.DictReader(io.TextIOWrapper(f,encoding="utf-8-sig")))

def normalize_oi(rows, *, quarantine=None):
    out=[]
    seen={}
    for row in rows:
        if row["symbol"]!="BTCUSDT":
            raise ValueError("wrong symbol")
        t=int(datetime.fromisoformat(row["create_time"]).replace(tzinfo=timezone.utc).timestamp())
        try:
            q=float(row["sum_open_interest"])
        except (ValueError, TypeError):
            q=float("nan")
        if not math.isfinite(q) or q<=0:
            if quarantine is None:
                raise ValueError("invalid OI value")
            quarantine.append(dict(event_time=t,reason="invalid_oi_value"))
            continue
        if t in seen and seen[t]!=q:
            raise ValueError("conflicting OI duplicate")
        seen[t]=q
    if quarantine is not None:
        for rejected in quarantine:
            seen.pop(rejected['event_time'],None)
    for t,q in sorted(seen.items()):
        prev=out[-1] if out else None
        change=100*(q/prev["open_interest_btc"]-1) if prev and t-prev["event_time"]==300 else None
        out.append(dict(event_time=t,available_at=t+300,open_interest_btc=q,change_pct=change,coverage_verified=False,source="binance_um_metrics",availability_basis="assumed_5m_delay"))
    return out

def normalize_funding(rows):
    out=[]
    for row in rows:
        stamp=int(row["calc_time"])
        rate=float(row["last_funding_rate"])
        interval=int(row["funding_interval_hours"])
        if not 10**12<=stamp<10**13 or not math.isfinite(rate) or not 0<interval<=24:
            raise ValueError("invalid funding row")
        t=stamp//1000
        if out and t<=out[-1]["event_time"]:
            raise ValueError("invalid funding sequence")
        out.append(dict(event_time=t,available_at=t+60,funding_rate=rate,interval_hours=interval,coverage_verified=False,source="binance_um_funding",availability_basis="assumed_60s_delay"))
    return out

def fetch_oi(day, *, quarantine=None):
    day=date.fromisoformat(day).isoformat()
    return normalize_oi(archive_rows(f"{ROOT}/daily/metrics/BTCUSDT/BTCUSDT-metrics-{day}.zip"),quarantine=quarantine)

def fetch_funding(month):
    month=date.fromisoformat(month+"-01").strftime("%Y-%m")
    return normalize_funding(archive_rows(f"{ROOT}/monthly/fundingRate/BTCUSDT/BTCUSDT-fundingRate-{month}.zip"))
