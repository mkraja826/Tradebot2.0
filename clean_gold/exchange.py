"""Read-only Gold market adapter using the existing demo transport."""
from datetime import datetime, timezone, timedelta
from .indicators import Candle

FRAMES = {"1m":60, "5m":300, "15m":900, "1h":3600, "4h":14400}
DEMO_HOST = "https://cdn-ind.testnet.deltaex.org"

class GoldMarket:
    def __init__(self, client):
        if client.base_url != DEMO_HOST or client.allow_orders:
            raise ValueError("Read-only demo client required")
        self.client = client

    def candles(self, frame, cutoff, count=250):
        if cutoff.tzinfo is None or frame not in FRAMES or not 1 <= count <= 1998:
            raise ValueError("Invalid candle request")
        seconds = FRAMES[frame]
        end = int(cutoff.timestamp())
        rows = self.client.candles(symbol="XAUTUSD", resolution=frame,
                                   start=end-(count+1)*seconds, end=end)
        # Existing API returns epoch candle timestamps. Opening-time convention
        # must be independently validated before runtime integration.
        result = []
        for row in rows:
            close_time = datetime.fromtimestamp(int(row["time"]), timezone.utc)+timedelta(seconds=seconds)
            if close_time <= cutoff:
                result.append(Candle(close_time, float(row["high"]), float(row["low"]), float(row["close"])))
        return sorted(result, key=lambda c:c.close_time)[-count:]

    def frames(self, cutoff):
        return {frame:self.candles(frame, cutoff) for frame in ("15m","1h","4h")}

    def wallet_observation(self):
        return self.client.wallet_balances()

    def ticker(self):
        return self.client.ticker("XAUTUSD")
