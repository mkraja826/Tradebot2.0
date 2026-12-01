"""Public FRED CSV snapshots for forward observation, not vintage backtests."""
import csv
import io
import math
import time
from datetime import date, datetime, timezone
from urllib.request import Request, urlopen

SERIES = {
    "broad_usd": ("DTWEXBGS", 10),
    "treasury_10y": ("DGS10", 7),
    "real_yield_10y": ("DFII10", 7),
    "fed_assets": ("WALCL", 21),
    "fed_policy_rate": ("DFF", 7),
    "cpi": ("CPIAUCSL", 65),
    "core_pce": ("PCEPILFE", 75),
    "payrolls": ("PAYEMS", 65),
    "unemployment": ("UNRATE", 65),
    "ppi": ("PPIACO", 65),
}

def parse(name, raw, received):
    series, max_days = SERIES[name]
    today = datetime.fromtimestamp(received, timezone.utc).date()
    rows = {}
    reader = csv.DictReader(io.StringIO(raw))
    if series not in (reader.fieldnames or []):
        raise ValueError("unexpected_series")
    for row in reader:
        stamp = date.fromisoformat(row.get("observation_date") or row["DATE"])
        if stamp > today:
            continue
        try:
            value = float(row[series])
        except (ValueError, TypeError):
            continue
        if math.isfinite(value):
            rows[stamp] = value
    if not rows:
        return None
    stamp = max(rows)
    if (today-stamp).days > max_days:
        return None
    return dict(provider="fred_public_csv", series=series,
                observation_date=stamp.isoformat(), value=rows[stamp],
                available_at=received, release_time_verified=False,
                vintage_verified=False, historical_backtest_eligible=False)

def fetch(name):
    series,_ = SERIES[name]
    url = "https://fred.stlouisfed.org/graph/fredgraph.csv?id="+series
    req = Request(url, headers={"User-Agent":"RecoverTrading/1.0"})
    with urlopen(req, timeout=10) as response:
        raw=response.read(2_000_001)
    if len(raw)>2_000_000:
        raise ValueError("response_bound")
    return parse(name,raw.decode("utf-8-sig"),time.time())

def collect():
    observations, errors = {}, {}
    for name in SERIES:
        try:
            observations[name]=fetch(name)
            if observations[name] is None:
                errors[name]="missing_or_stale"
        except Exception as exc:
            observations[name]=None
            errors[name]=type(exc).__name__
    return observations, errors
