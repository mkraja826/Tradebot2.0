"""Pure decision model for offline Gold demo research; no exchange I/O."""
from datetime import datetime
from zoneinfo import ZoneInfo
from math import isfinite

NY = ZoneInfo("America/New_York")

def direction(confirmed_pairs):
    """Exactly three (close, EMA50) pairs: 15m, 1h, 4h."""
    if len(confirmed_pairs) != 3 or not all(isfinite(v) for p in confirmed_pairs for v in p):
        return None
    bulls = sum(c > e for c, e in confirmed_pairs)
    bears = sum(c < e for c, e in confirmed_pairs)
    return "long" if bulls >= 2 else "short" if bears >= 2 else None

def eligible(bar_close, last_trade_date, flat):
    if bar_close.tzinfo is None:
        raise ValueError("Timezone-aware bar close required")
    ny = bar_close.astimezone(NY)
    minute = ny.hour * 60 + ny.minute
    return flat and ny.weekday() < 5 and 570 <= minute < 750 and ny.date() != last_trade_date

def bracket(side, fill, atr, multiplier=1.5):
    """Immutable price levels computed from initial confirmed ATR."""
    if side not in ("long", "short") or not all(isfinite(v) and v > 0 for v in (fill, atr, multiplier)):
        raise ValueError("Invalid bracket inputs")
    distance = atr * multiplier
    sign = 1 if side == "long" else -1
    stop, target = fill - sign * distance, fill + sign * 3 * distance
    if min(stop, target) <= 0:
        raise ValueError("Invalid bracket price")
    return stop, target
