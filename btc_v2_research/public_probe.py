"""Standalone BTC public REST probe. No trading credentials or order methods."""
import json
import math
import time
import urllib.request
from urllib.error import HTTPError
from datetime import datetime, timezone

ENDPOINTS = {
    "bybit": ("https://api.bybit.com/v5/market/tickers?category=linear&symbol=BTCUSDT", ("result","list",0,"lastPrice"), ("result","list",0,"symbol"), "BTCUSDT"),
    "binance": ("https://fapi.binance.com/fapi/v1/ticker/price?symbol=BTCUSDT", ("price",), ("symbol",), "BTCUSDT"),
    "delta": ("https://api.india.delta.exchange/v2/tickers/BTCUSD", ("result","close"), ("result","symbol"), "BTCUSD"),
    "coinbase": ("https://api.exchange.coinbase.com/products/BTC-USD/ticker", ("price",), None, None),
    "deribit": ("https://www.deribit.com/api/v2/public/ticker?instrument_name=BTC-PERPETUAL", ("result","last_price"), ("result","instrument_name"), "BTC-PERPETUAL"),
}

def lookup(data, path):
    for key in path:
        data = data[key]
    return data

def validate(provider, data):
    _, price_path, symbol_path, symbol = ENDPOINTS[provider]
    if provider == "bybit" and data.get("retCode") != 0:
        raise ValueError("provider error")
    if provider == "delta" and data.get("success") is not True:
        raise ValueError("provider error")
    if provider == "deribit" and data.get("error"):
        raise ValueError("provider error")
    if symbol_path and lookup(data, symbol_path) != symbol:
        raise ValueError("symbol mismatch")
    raw = lookup(data, price_path)
    if isinstance(raw, bool):
        raise ValueError("invalid price")
    price = float(raw)
    if not math.isfinite(price) or price <= 0:
        raise ValueError("invalid price")
    return price

def freshness(provider, data, now=None):
    """Classify source timestamp; Bybit response time is not trade time."""
    now = time.time() if now is None else now
    try:
        if provider == "coinbase":
            stamp = datetime.fromisoformat(data["time"].replace("Z","+00:00"))
            if stamp.tzinfo is None:
                raise ValueError("timezone missing")
            epoch = stamp.timestamp()
        elif provider == "deribit":
            epoch = float(data["result"]["timestamp"]) / 1000
        elif provider == "binance":
            epoch = float(data["time"]) / 1000
        else:
            return {"freshness":"unverified","timestamp_kind":"unknown"}
        age = now - epoch
        if not math.isfinite(age) or epoch <= 0:
            raise ValueError("invalid timestamp")
        return {"freshness":"future" if age < -5 else "stale" if age > 30 else "recent",
                "source_age_seconds":round(age,3),
                "timestamp_kind":"provider_reported"}
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError):
        return {"freshness":"unverified","timestamp_kind":"unknown"}

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def probe(provider, opener=None):
    url = ENDPOINTS[provider][0]
    opener = opener or urllib.request.build_opener(NoRedirect())
    start = time.monotonic()
    report = {"provider": provider, "checked_at": datetime.now(timezone.utc).isoformat(),
              "status": "failed", "freshness": "unverified"}
    try:
        request = urllib.request.Request(url, headers={"User-Agent":"RecoverBTCResearch/1.0","Accept":"application/json"})
        with opener.open(request, timeout=8) as response:
            raw = response.read(262145)
            if len(raw) > 262144:
                raise ValueError("response exceeds limit")
            data = json.loads(raw)
            report["price"] = validate(provider, data)
            report.update(freshness(provider, data))
            if provider in ("bybit", "deribit"):
                from btc_v2_research.derivatives import normalize
                report["derivatives"] = normalize(provider, data)
            report["status"] = "schema_valid"
    except HTTPError as exc:
        report["error"] = "rate_limited" if exc.code == 429 else "http_" + str(exc.code)
    except (OSError, ValueError, TypeError, KeyError, IndexError, OverflowError, AttributeError) as exc:
        report["error"] = type(exc).__name__
    report["latency_ms"] = round((time.monotonic()-start)*1000, 2)
    return report

def main():
    reports = [probe(provider) for provider in ENDPOINTS]
    print(json.dumps({"mode":"public_research_only","reports":reports}, indent=2))
    return 0 if all(r["status"] == "schema_valid" for r in reports) else 1

if __name__ == "__main__":
    raise SystemExit(main())
