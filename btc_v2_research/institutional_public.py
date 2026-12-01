"""Forward-only public institutional and liquidity observations."""
import json
import math
import time
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from urllib.parse import urlencode

CFTC = "https://publicreporting.cftc.gov/resource/gpe5-46if.json"
STABLE = "https://stablecoins.llama.fi/stablecoincharts/all"

def get(url):
    with urlopen(Request(url,headers={"User-Agent":"RecoverTrading/1.0"}),timeout=10) as r:
        raw=r.read(2_000_001)
    if len(raw)>2_000_000:
        raise ValueError("response_bound")
    return json.loads(raw)

def positioning(rows, now):
    valid=[]
    for row in rows:
        if row.get("cftc_contract_market_code")!="133741":
            continue
        stamp=datetime.fromisoformat(row["report_date_as_yyyy_mm_dd"]).replace(tzinfo=timezone.utc).timestamp()
        if not 0<=now-stamp<=14*86400:
            continue
        long=int(row["lev_money_positions_long"])
        short=int(row["lev_money_positions_short"])
        oi=int(row["open_interest_all"])
        if min(long,short)>=0 and oi>0 and max(long,short)<=oi:
            valid.append((stamp,long,short,oi))
    if not valid:
        return None
    stamp,long,short,oi=max(valid)
    return dict(provider="cftc_tff",observation_time=stamp,available_at=now,
                leveraged_money_net_contracts=long-short,open_interest_contracts=oi,
                net_fraction=(long-short)/oi,release_time_verified=False,
                historical_backtest_eligible=False)

def stablecoin_supply(rows, now):
    valid=[]
    for row in rows:
        stamp=int(row["date"])
        supply=float(row["totalCirculatingUSD"]["peggedUSD"])
        if math.isfinite(supply) and supply>0 and 0<=now-stamp<=3*86400:
            valid.append((stamp,supply))
    if not valid:
        return None
    stamp,supply=max(valid)
    return dict(provider="defillama",observation_time=stamp,available_at=now,
                usd_pegged_supply_usd=supply,exchange_flow_verified=False,
                historical_backtest_eligible=False)

def collect():
    queries={
        "cftc":lambda: positioning(get(CFTC+"?"+urlencode({
            "$where":"cftc_contract_market_code='133741'",
            "$order":"report_date_as_yyyy_mm_dd DESC","$limit":4})),time.time()),
        "stablecoins":lambda: stablecoin_supply(get(STABLE),time.time()),
    }
    observations,errors={},{}
    for name,fetch in queries.items():
        try:
            observations[name]=fetch()
            if observations[name] is None:
                errors[name]="missing_or_stale"
        except Exception as exc:
            observations[name]=None
            errors[name]=type(exc).__name__
    return observations,errors
