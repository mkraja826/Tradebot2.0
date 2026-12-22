"""Offline indicators matching Pine's EMA and Wilder ATR recurrences."""
from dataclasses import dataclass
from datetime import datetime
from math import isfinite

@dataclass(frozen=True)
class Candle:
    close_time: datetime
    high: float
    low: float
    close: float

def confirmed(candles, as_of):
    if as_of.tzinfo is None:
        raise ValueError("Timezone-aware cutoff required")
    rows = []
    for c in candles:
        if c.close_time.tzinfo is None:
            raise ValueError("Timezone-aware candle required")
        if c.close_time <= as_of:
            if not all(isfinite(v) for v in (c.high, c.low, c.close)) or not c.low <= c.close <= c.high:
                raise ValueError("Invalid candle")
            rows.append(c)
    rows.sort(key=lambda c: c.close_time)
    if any(a.close_time == b.close_time for a,b in zip(rows,rows[1:])):
        raise ValueError("Duplicate candle")
    return rows

def ema(values, length=50):
    if length < 1:
        raise ValueError("Invalid length")
    if not values:
        return None
    alpha = 2 / (length + 1)
    result = values[0]
    for value in values[1:]:
        result = alpha * value + (1-alpha) * result
    return result

def atr(candles, length=14):
    if length < 1:
        raise ValueError("Invalid length")
    if len(candles) < length:
        return None
    ranges = []
    previous = None
    for c in candles:
        tr = c.high-c.low if previous is None else max(c.high-c.low, abs(c.high-previous), abs(c.low-previous))
        ranges.append(tr)
        previous = c.close
    result = sum(ranges[:length])/length
    for tr in ranges[length:]:
        result = (result*(length-1)+tr)/length
    return result

def snapshot(frames, as_of):
    """Caller supplies exchange-aligned native 15m, 1h, 4h candles.
    Use execution bar OPEN as cutoff to match Pine previous HTF bar semantics.
    """
    pairs = []
    for frame in ("15m","1h","4h"):
        rows = confirmed(frames[frame], as_of)
        if len(rows) < 50:
            return None
        pairs.append((rows[-1].close, ema([c.close for c in rows])))
        if frame == "15m":
            initial_atr = atr(rows)
    return tuple(pairs), initial_atr
