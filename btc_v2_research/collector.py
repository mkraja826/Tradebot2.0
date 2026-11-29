"""Public research snapshots; never submits orders."""
import time
import json
from concurrent.futures import ThreadPoolExecutor
from btc_v2_research.public_probe import ENDPOINTS, probe

MARKETS = {
    "bybit": ("BTCUSDT","USDT","linear_perpetual"),
    "binance": ("BTCUSDT","USDT","linear_perpetual"),
    "delta": ("BTCUSD","USD","perpetual"),
    "coinbase": ("BTC-USD","USD","spot"),
    "deribit": ("BTC-PERPETUAL","USD","inverse_perpetual"),
}

def collect_one(provider, fetch=probe, sleep=time.sleep):
    attempts = []
    for index in range(3):
        result = fetch(provider)
        attempts.append(result)
        error = result.get("error","")
        if result["status"] == "schema_valid":
            break
        # Never retry throttling, invalid schemas, or permanent HTTP errors.
        if error not in {"TimeoutError","URLError","ConnectionError","http_500","http_502","http_503","http_504"}:
            break
        if index < 2:
            sleep(2 ** index)
    symbol, quote, market = MARKETS[provider]
    return {**result,"symbol":symbol,"quote_currency":quote,
            "market_type":market,"attempt_count":len(attempts),
            "attempts":attempts,
            "usable_recent":result["status"]=="schema_valid" and result.get("freshness")=="recent"}

def collect_all(fetch=probe, derivatives_fetch=None):
    with ThreadPoolExecutor(max_workers=5) as pool:
        rows = list(pool.map(lambda p: collect_one(p,fetch), ENDPOINTS))
    if derivatives_fetch is not None or fetch is probe:
        from btc_v2_research.binance_derivatives import collect
        extra=(derivatives_fetch or collect)()
        row=next(r for r in rows if r["provider"]=="binance")
        row["derivatives_endpoints"]=extra
        oi=extra.get("oi",{})
        if oi.get("status")=="schema_valid":
            row["derivatives"]=oi["data"]
    return {"mode":"public_research_only","providers":rows,
            "schema_valid_count":sum(r["status"]=="schema_valid" for r in rows),
            "recent_count":sum(r["usable_recent"] for r in rows),
            "expected_count":len(ENDPOINTS)}

if __name__ == "__main__":
    print(json.dumps(collect_all(),indent=2,allow_nan=False))
