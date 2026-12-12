"""Isolated Gold V2.2 signal hypotheses. No broker, order or runtime imports.

These functions accept externally validated research inputs. They do not
authenticate a feed, approve a strategy or establish trading profitability.
All thresholds are provisional and must be validated out of sample.
"""
from dataclasses import dataclass
from math import isfinite
from statistics import median, pstdev

SYMBOL = "XAUTUSD"
STEP = 300


@dataclass(frozen=True)
class Bar:
    ts: int
    o: float
    h: float
    l: float
    c: float
    volume: float = 0.0


def result(family, status, direction=None, **evidence):
    return dict(symbol=SYMBOL, family=family, status=status,
                direction=direction, execution_eligible=False,
                execution_effect="none", evidence=evidence)


def valid(bars, as_of, minimum):
    if type(as_of) is not int or len(bars) < minimum:
        return False
    try:
        return (all(type(b.ts) is int and b.ts % STEP == 0
                    and all(isfinite(x) for x in (b.o,b.h,b.l,b.c,b.volume))
                    and 0 < b.l <= min(b.o,b.c) <= max(b.o,b.c) <= b.h
                    and b.volume >= 0 for b in bars)
                and all(b.ts-a.ts == STEP for a,b in zip(bars,bars[1:]))
                and 0 <= as_of-bars[-1].ts < STEP)
    except (TypeError, ValueError, AttributeError, OverflowError):
        return False


def volatility_expansion(bars, as_of):
    family = "mark_volatility_expansion"
    if not valid(bars, as_of, 26):
        return result(family, "input_unverified")
    baseline, compressed, last = bars[-26:-6], bars[-6:-1], bars[-1]
    normal = median(b.h-b.l for b in baseline)
    quiet = median(b.h-b.l for b in compressed)
    high, low = max(b.h for b in compressed), min(b.l for b in compressed)
    if normal <= 0 or quiet > .6*normal or last.h-last.l < 1.25*normal:
        return result(family, "no_signal")
    direction = "LONG" if last.c > high else "SHORT" if last.c < low else None
    return result(family, "candidate" if direction else "no_signal", direction,
                  baseline_range=normal, compression_range=quiet,
                  reference_close=last.c, range_high=high, range_low=low)


def vwap_mean_reversion(bars, as_of, *, source, session_start, session_end):
    family = "mark_vwap_mean_reversion"
    # This explicit source label is a research input contract, not verification.
    if source != "externally_verified_xaut_trade_volume_candles":
        return result(family, "volume_source_unverified")
    if not valid(bars, as_of, 21) or not session_valid(session_start, session_end):
        return result(family, "input_unverified")
    if not session_start <= as_of < session_end:
        return result(family, "outside_session")
    rows = [b for b in bars if session_start < b.ts <= as_of]
    if (len(rows) < 21 or rows[0].ts != session_start+STEP
            or any(b.volume <= 0 for b in rows)):
        return result(family, "volume_or_session_incomplete")
    prior, last = rows[:-1], rows[-1]
    # Candle typical-price approximation, not exact trade-tape VWAP.
    prices = [(b.h+b.l+b.c)/3 for b in prior]
    volume = sum(b.volume for b in prior)
    fair = sum(p*b.volume for p,b in zip(prices,prior))/volume
    deviation = pstdev(prices)
    if not isfinite(fair) or not isfinite(deviation) or deviation <= 0:
        return result(family, "dispersion_unverified")
    previous = (prior[-1].c-fair)/deviation
    current = (last.c-fair)/deviation
    direction = ("LONG" if previous <= -2 and -2 < current < 0
                 and last.c > prior[-1].c else
                 "SHORT" if previous >= 2 and 0 < current < 2
                 and last.c < prior[-1].c else None)
    return result(family, "candidate" if direction else "no_signal", direction,
                  vwap_approximation=fair, prior_z=previous, current_z=current,
                  reference_close=last.c)


def session_valid(start, end):
    return (type(start) is int and type(end) is int and
            start % STEP == 0 and end % STEP == 0 and start < end)


def opening_range_breakout(bars, as_of, *, session_start, session_end,
                           opening_minutes=30):
    family = "mark_opening_range_breakout"
    # UTC bounds must come from a separately reviewed session calendar.
    if not session_valid(session_start,session_end) or not valid(bars,as_of,2):
        return result(family, "input_unverified")
    if type(opening_minutes) is not int or opening_minutes < 5 or opening_minutes % 5:
        return result(family, "invalid_range_duration")
    range_end = session_start + opening_minutes*60
    if range_end >= session_end or not range_end < as_of < session_end:
        return result(family, "outside_entry_window")
    rows = [b for b in bars if session_start < b.ts <= range_end]
    expected = list(range(session_start+STEP,range_end+1,STEP))
    if [b.ts for b in rows] != expected or bars[-1].ts <= range_end:
        return result(family, "opening_range_incomplete")
    high, low = max(b.h for b in rows), min(b.l for b in rows)
    prev, last = bars[-2:]
    if high <= low:
        return result(family, "invalid_opening_range")
    direction = ("LONG" if prev.c <= high < last.c else
                 "SHORT" if prev.c >= low > last.c else None)
    return result(family, "candidate" if direction else "no_signal", direction,
                  range_high=high, range_low=low, reference_close=last.c)
