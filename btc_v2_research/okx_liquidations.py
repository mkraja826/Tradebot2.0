"""Indicative OKX liquidation reports, not exchange-wide execution totals."""
from collections import OrderedDict
from btc_v2_research.okx_public import positive, INSTRUMENT
import math

def normalize(message, multiplier, received):
    if message.get("arg", {}).get("channel") != "liquidation-orders":
        raise ValueError("unexpected_channel")
    for group in message["data"]:
        if group.get("instId") != INSTRUMENT:
            continue
        for item in group["details"]:
            side, position = item["side"], item["posSide"]
            if (side, position) not in (("buy","short"),("sell","long")):
                continue
            stamp = int(item["ts"])/1000
            if not math.isfinite(received) or not 0 <= received-stamp <= 60:
                continue
            size = positive(item["sz"])*positive(multiplier)
            price = positive(item["bkPx"])
            key = (stamp,side,position,str(size),str(price))
            yield key, dict(event_time=stamp,available_at=received,
                side=side,size_btc=float(size),estimated_notional_usdt=float(size*price))

class Liquidations:
    def __init__(self, limit=10000):
        if limit<1:
            raise ValueError("invalid_limit")
        self.limit=limit
        self.events=OrderedDict()
        self.evicted_at=None

    def ingest(self, message, multiplier, received):
        for key,row in normalize(message,multiplier,received):
            if key in self.events:
                continue
            self.events[key]=row
            if len(self.events)>self.limit:
                _,removed=self.events.popitem(last=False)
                self.evicted_at=max(self.evicted_at or 0,removed["event_time"])

    def observation(self, now, started):
        if now-started<60 or (self.evicted_at is not None and self.evicted_at>=now-60):
            return None
        rows=[r for r in self.events.values() if now-60<=r["event_time"]<=r["available_at"]<=now]
        if not rows:
            return None
        return dict(provider="okx_public",event_time=max(r["event_time"] for r in rows),
            available_at=max(r["available_at"] for r in rows),
            local_window_observed=True,exchange_completeness_verified=False,
            forced_buy_notional=sum(r["estimated_notional_usdt"] for r in rows if r["side"]=="buy"),
            forced_sell_notional=sum(r["estimated_notional_usdt"] for r in rows if r["side"]=="sell"))
