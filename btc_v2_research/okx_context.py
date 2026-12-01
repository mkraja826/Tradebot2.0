"""Session-local OKX observations; no execution or broker access."""
from collections import deque
import asyncio
import math
import time
from btc_v2_research.okx_public import messages, normalize_trade, positive, INSTRUMENT

class Context:
    def __init__(self, btc_per_contract):
        self.multiplier = positive(btc_per_contract)
        self.reset()

    def reset(self):
        self.started = time.time()
        self.trades = deque(maxlen=100000)
        self.oi = deque(maxlen=600)
        self.book = None
        self.funding = None
        self.evicted = False
        self.last = None

    def ingest(self, msg, received):
        channel = msg["arg"]["channel"]
        for row in msg["data"]:
            if row.get("instId", INSTRUMENT) != INSTRUMENT:
                raise ValueError("foreign_instrument")
            if channel == "trades":
                trade = normalize_trade(row, self.multiplier, received)
                if len(self.trades) == self.trades.maxlen:
                    self.evicted = True
                self.trades.append(trade)
            elif channel == "books5":
                stamp = int(row["ts"])/1000
                if not 0 <= received-stamp <= 10:
                    raise ValueError("stale_book")
                bids, asks = row["bids"], row["asks"]
                if not bids or not asks:
                    raise ValueError("empty_book")
                if positive(bids[0][0]) >= positive(asks[0][0]):
                    raise ValueError("crossed_book")
                b = sum(positive(x[1]) for x in bids)
                a = sum(positive(x[1]) for x in asks)
                self.book = (stamp, float((b-a)/(b+a)))
            elif channel == "open-interest":
                stamp = int(row["ts"])/1000
                if not 0 <= received-stamp <= 20:
                    raise ValueError("stale_oi")
                if not self.oi or stamp-self.oi[-1][0] >= 1:
                    self.oi.append((stamp,float(positive(row["oiCcy"]))))
            elif channel == "funding-rate":
                stamp = int(row["ts"])/1000
                rate = float(row["fundingRate"])
                interval = int(row["nextFundingTime"])-int(row["fundingTime"])
                if not math.isfinite(rate) or interval <= 0:
                    raise ValueError("invalid_funding")
                self.funding = (stamp, rate, interval)
        self.last = received

    def observations(self, now):
        out = dict(flow=None, book=None, oi=None, funding=None,
                   liquidations=None, exchange_completeness_verified=False)
        if self.last is None or not 0 <= now-self.last <= 20:
            return out
        def row(stamp, **fields):
            return dict(event_time=stamp, available_at=now,
                        local_window_observed=True, provider="okx_public", **fields)
        recent = [t for t in self.trades if 0 <= now-t["event_time"] <= 60]
        if now-self.started >= 60 and recent and not self.evicted:
            buy = sum(t["size_btc"] for t in recent if t["side"]=="buy")
            sell = sum(t["size_btc"] for t in recent if t["side"]=="sell")
            if buy+sell > 0 and now-max(t["event_time"] for t in recent)<=30:
                out["flow"] = row(max(t["event_time"] for t in recent),
                                  delta_ratio=(buy-sell)/(buy+sell),
                                  volume_delta_btc=buy-sell)
        if self.book and 0 <= now-self.book[0] <= 10:
            # Five levels are not proof of the existing ten-basis-point band.
            out["book5"] = row(self.book[0], imbalance=self.book[1])
        if self.oi and 0 <= now-self.oi[-1][0] <= 20:
            old = [x for x in self.oi if 300 <= now-x[0] <= 315]
            if old:
                out["oi"] = row(self.oi[-1][0], change_pct=(self.oi[-1][1]/old[-1][1]-1)*100)
        if self.funding and 0 <= now-self.funding[0] <= 120 and self.funding[2]==28800000:
            out["funding"] = row(self.funding[0], funding_rate=self.funding[1])
        return out

async def supervise(state, stop, connect):
    delay = 1
    while not stop.is_set():
        state.reset()
        try:
            async for msg, received in messages(connect, stop):
                state.ingest(msg, received)
                delay = 1
        except asyncio.CancelledError:
            raise
        except Exception:
            pass
        finally:
            state.reset()
        for _ in range(delay):
            if stop.is_set():
                return
            await asyncio.sleep(1)
        delay = min(60, delay*2)
