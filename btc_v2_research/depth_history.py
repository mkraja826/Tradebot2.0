"""Aggregated depth proxy, not reconstructed order book."""
from collections import defaultdict
from datetime import datetime,date,timezone
from decimal import Decimal
from btc_v2_research.derivatives_history import archive_rows,ROOT

def normalize_depth(rows,band="1"):
    band=Decimal(band)
    if not band.is_finite() or band<=0:
        raise ValueError("invalid band")
    groups=defaultdict(dict)
    for row in rows:
        dt=datetime.fromisoformat(row["timestamp"])
        t=int((dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt).timestamp())
        pct=Decimal(row["percentage"])
        depth=Decimal(row["depth"])
        value=Decimal(row["notional"])
        if not all(x.is_finite() for x in (pct,depth,value)) or min(depth,value)<0 or pct==0:
            raise ValueError("invalid depth row")
        pair=(depth,value)
        if pct in groups[t] and groups[t][pct]!=pair:
            raise ValueError("conflicting depth observation")
        groups[t][pct]=pair
    out=[]
    for t,g in sorted(groups.items()):
        bid=g.get(-band)
        ask=g.get(band)
        imbalance=None
        if bid is not None and ask is not None and bid[1]+ask[1]>0:
            imbalance=float((bid[1]-ask[1])/(bid[1]+ask[1]))
        out.append(dict(event_time=t,available_at=t+2,imbalance=imbalance,band_pct=float(band),paired=imbalance is not None,coverage_verified=False,source="binance_um_bookDepth",availability_basis="assumed_2s_delay"))
    return out

def fetch_depth(day,band="1"):
    day=date.fromisoformat(day).isoformat()
    return normalize_depth(archive_rows(f"{ROOT}/daily/bookDepth/BTCUSDT/BTCUSDT-bookDepth-{day}.zip"),band)
