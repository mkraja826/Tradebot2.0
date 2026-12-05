"""Read-only candle proxy; no broker credentials or order routes."""
import json
import math
import time
from urllib.parse import urlencode
from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler

class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

class DashboardChartAdapter:
    def read(self, query):
        allowed = {"symbol", "period", "page"}
        if set(query) - allowed or any(len(v) != 1 for v in query.values()):
            raise ValueError("Invalid chart query")
        symbol = query.get("symbol", ["BTCUSD"])[0]
        period = query.get("period", ["5m"])[0]
        page = query.get("page", ["0"])[0]
        if symbol not in ("BTCUSD", "XAUTUSD") or period not in ("1m", "5m", "15m", "1h") or page != "0":
            raise ValueError("Unsupported chart query")
        url = "http://127.0.0.1:8765/api/chart-desk?" + urlencode({"symbol": symbol, "period": period, "page": page})
        opener = build_opener(ProxyHandler({}), _NoRedirect())
        with opener.open(url, timeout=4) as response:
            raw = response.read(1_000_001)
        if len(raw) > 1_000_000:
            raise ValueError("Oversized chart response")
        data = json.loads(raw)
        if data.get("symbol") != symbol or data.get("period") != period or not isinstance(data.get("bars"), list):
            raise ValueError("Invalid chart response")
        bars = []
        for row in data["bars"][:1000]:
            if not isinstance(row, list) or len(row) < 5:
                continue
            try:
                t, o, h, l, c = map(float, row[:5])
            except (TypeError, ValueError, OverflowError):
                continue
            if all(map(math.isfinite, (t,o,h,l,c))) and t > 0 and 0 < l <= min(o,c) <= max(o,c) <= h:
                bars.append([t,o,h,l,c])
        if not bars:
            raise ValueError("No valid candles")
        bars = sorted({row[0]: row for row in bars}.values(), key=lambda row: row[0])
        step = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600}[period]
        now = time.time()
        if not -30 <= now - bars[-1][0] <= step * 2 + 90:
            raise ValueError("Stale or future candle feed")
        quote = data.get("quote") or {}
        quote = {k: v for k, v in quote.items() if k in ("price", "time") and
                 type(v) in (int, float) and math.isfinite(v)} if isinstance(quote, dict) else {}
        if quote.get("price", 0) <= 0 or not -10 <= now - quote.get("time", 0) <= 30:
            quote = {}
        return {"symbol": symbol, "period": period, "bars": bars,
                "quote": quote, "latest_candle_at": bars[-1][0], "received_at": now,
                "source": "existing_loopback_chart_feed", "account": None}
