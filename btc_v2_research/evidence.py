"""Bounded read-only source audit. Capture transport and schema separately."""
import concurrent.futures
import csv
import io
import json
import math
from datetime import datetime, timezone
from xml.etree.ElementTree import ParseError
from urllib.error import HTTPError
from urllib.request import Request, build_opener

from btc_v2_research import binance_derivatives, macro, public_probe

from btc_v2_research import context_sources

CM = "https://community-api.coinmetrics.io/v4/timeseries/asset-metrics?"
SOURCES = {
    **context_sources.URLS,
    **{name: spec[0] for name, spec in public_probe.ENDPOINTS.items()},
    **binance_derivatives.ENDPOINTS,
    **{series: "https://fred.stlouisfed.org/graph/fredgraph.csv?id=" + series
       for series in macro.SERIES.values()},
    "network": CM + "assets=btc&metrics=AdrActCnt,TxCnt&frequency=1d&page_size=2&paging_from=end",
    "exchange_flows": CM + "assets=btc&metrics=FlowInExNtv,FlowOutExNtv&frequency=1d&page_size=2&paging_from=end",
    "stablecoins": "https://stablecoins.llama.fi/stablecoincharts/all",
    "sentiment": "https://api.alternative.me/fng/?limit=2",
    "cme_positioning": "https://publicreporting.cftc.gov/resource/gpe5-46if.json?"
                       "cftc_contract_market_code=133741&$order=report_date_as_yyyy_mm_dd%20DESC&$limit=2",
}

def finite(value):
    if isinstance(value, bool) or not math.isfinite(float(value)):
        raise ValueError("invalid number")
    return float(value)

def decode(name, raw, now):
    if name in context_sources.URLS:
        return context_sources.decode(name,raw,now)
    if name in macro.SERIES.values():
        row = macro.parse(raw, name, now.date())
        dates = [r["observation_date"] for r in csv.DictReader(io.StringIO(raw))
                 if r.get(name) not in (None, "", ".")]
        return {**row, "first_returned_date": min(dates)}
    data = json.loads(raw)
    if name in public_probe.ENDPOINTS:
        return {"price": public_probe.validate(name, data),
                **public_probe.freshness(name, data, now.timestamp())}
    if name in binance_derivatives.ENDPOINTS:
        row = binance_derivatives.normalize(name, data)
        key = {"oi":"open_interest", "premium":"funding_rate", "positioning":"long_short_account_ratio"}[name]
        finite(row[key])
        finite(row["source_timestamp_ms"])
        return row
    if name in ("network", "exchange_flows"):
        row = max(data["data"], key=lambda r: r["time"])
        if row["asset"] != "btc":
            raise ValueError("asset mismatch")
        keys = ("AdrActCnt","TxCnt") if name == "network" else ("FlowInExNtv","FlowOutExNtv")
        stamp = datetime.fromisoformat(row["time"].replace("Z","+00:00"))
        values = {k: finite(row[k]) for k in keys}
    elif name == "cme_positioning":
        row = data[0]
        if row["cftc_contract_market_code"] != "133741":
            raise ValueError("contract mismatch")
        stamp = datetime.fromisoformat(row["report_date_as_yyyy_mm_dd"]).replace(tzinfo=timezone.utc)
        values = {k: finite(row[k]) for k in ("lev_money_positions_long","lev_money_positions_short")}
    elif name == "sentiment":
        row = data["data"][0]
        stamp = datetime.fromtimestamp(int(row["timestamp"]), timezone.utc)
        values = {"fear_greed_index": finite(row["value"])}
    else:
        row = max(data, key=lambda r: int(r["date"]))
        stamp = datetime.fromtimestamp(int(row["date"]), timezone.utc)
        values = {"usd_pegged_circulation_usd": finite(row["totalCirculatingUSD"]["peggedUSD"])}
    if stamp > now:
        raise ValueError("future observation")
    return {"observation_time": stamp.isoformat(), "values": values, "publication_time_verified":False}

def inspect(name):
    now = datetime.now(timezone.utc)
    report = {"source":name, "url":SOURCES[name], "checked_at":now.isoformat()}
    try:
        req = Request(SOURCES[name], headers={"User-Agent":"Recover-BTC-V2-research/1"})
        with build_opener(public_probe.NoRedirect()).open(req, timeout=8) as response:
            report.update(http=response.status, limit_headers={k:v for k,v in response.headers.items()
                          if "ratelimit" in k.lower() or "used-weight" in k.lower() or k.lower()=="retry-after"})
            raw = response.read(2**21 + 1)
        if len(raw)>2**21:
            raise ValueError("size bound exceeded")
        report.update(status="observed", observation=decode(name,raw.decode("utf-8-sig"),now))
    except (OSError,ValueError,TypeError,KeyError,IndexError,OverflowError,ParseError) as exc:
        report.update(status="unavailable", error=type(exc).__name__)
        if isinstance(exc,HTTPError):
            report.update(http=exc.code,retry_after=exc.headers.get("Retry-After"))
    return report

def audit():
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(inspect,SOURCES))

if __name__ == "__main__":
    print(json.dumps(audit(), indent=2, allow_nan=False))
