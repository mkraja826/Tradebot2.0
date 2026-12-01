"""Read-only OKX BTC-USDT-SWAP market feed primitives."""
import math
from decimal import Decimal
import json
import asyncio
import time

INSTRUMENT = "BTC-USDT-SWAP"
URL = "wss://ws.okx.com/ws/v5/public"
CHANNELS = ("tickers", "trades", "books5", "funding-rate", "open-interest")

def positive(value):
    n = Decimal(str(value))
    if not n.is_finite() or n <= 0:
        raise ValueError("invalid_positive_quantity")
    return n

def contract_value(row):
    if (row.get("instId") != INSTRUMENT or row.get("ctValCcy") != "BTC"
            or row.get("ctType") != "linear"):
        raise ValueError("unexpected_contract")
    return positive(row["ctVal"]) * positive(row["ctMult"])

def normalize_trade(row, btc_per_contract, received):
    if row.get("instId") != INSTRUMENT or row.get("side") not in ("buy", "sell"):
        raise ValueError("unexpected_trade")
    stamp = int(row["ts"]) / 1000
    if not math.isfinite(received) or not 0 <= received - stamp <= 10:
        raise ValueError("stale_or_future_trade")
    return dict(provider="okx_public", trade_id=str(row["tradeId"]),
                side=row["side"], price=float(positive(row["px"])),
                size_btc=float(positive(row["sz"]) * positive(btc_per_contract)),
                event_time=stamp, available_at=received)

async def messages(connect, stop):
    """Yield public frames; caller must reset state on disconnect."""
    async with connect(URL, open_timeout=10, max_size=2_000_000,
                       max_queue=64) as ws:
        await ws.send(json.dumps({"op":"subscribe","args":[
            {"channel":c,"instId":INSTRUMENT} for c in CHANNELS]}))
        pending = set(CHANNELS)
        deadline = time.monotonic() + 15
        while not stop.is_set():
            if pending and time.monotonic() >= deadline:
                raise TimeoutError("subscription_timeout")
            try:
                raw = await asyncio.wait_for(ws.recv(), 5 if pending else 20)
            except asyncio.TimeoutError:
                if pending:
                    continue
                await ws.send("ping")
                raw = await asyncio.wait_for(ws.recv(), 10)
            if raw == "pong":
                continue
            msg = json.loads(raw)
            if msg.get("event") == "error":
                raise ValueError("subscription_error")
            arg = msg.get("arg", {})
            if msg.get("event") == "subscribe":
                if arg.get("instId") == INSTRUMENT:
                    pending.discard(arg.get("channel"))
                continue
            if "data" not in msg:
                continue
            if arg.get("instId") != INSTRUMENT or arg.get("channel") not in CHANNELS:
                raise ValueError("unexpected_channel")
            yield msg, time.time()
