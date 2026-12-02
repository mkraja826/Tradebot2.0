"""Additional BTC entry hypotheses for shadow evaluation only."""
import math
from btc_v2_research.intraday_signals import completed, ema

def _number(value):
    if isinstance(value, bool):
        raise ValueError("invalid_numeric_input")
    n = float(value)
    if not math.isfinite(n):
        raise ValueError("invalid_numeric_input")
    return n

def _bars(rows, asof):
    # Validate ordering before bisecting; ignore unfinished candles entirely.
    times = [_number(r["time"]) for r in rows]
    if any(b <= a for a, b in zip(times, times[1:])):
        raise ValueError("unordered_candles")
    bars = completed(rows, 300, asof)[-22:]
    if len(bars) < 22 or not 0 <= asof - bars[-1]["time"] - 300 < 300:
        raise ValueError("stale_or_insufficient_candles")
    if any(b["time"] - a["time"] != 300 for a,b in zip(bars,bars[1:])):
        raise ValueError("candle_gap")
    out = []
    for row in bars:
        o,h,l,c = (_number(row[k]) for k in ("open","high","low","close"))
        if l <= 0 or not l <= min(o,c) <= max(o,c) <= h:
            raise ValueError("invalid_ohlc")
        out.append((o,h,l,c))
    return out

def produce(five, context, weighted):
    """Return explicit, independently testable directional hypotheses."""
    empty = dict(ema_pullback=0, range_reversion=0, flow_momentum=0)
    if context.get("status") != "observed":
        return dict(candidates=empty, reason="context_unavailable", execution_eligible=False)
    try:
        asof = _number(context["asof"])
        atr = _number(context["atr"])
        if atr <= 0 or weighted.get("asof") != asof:
            raise ValueError("invalid_or_mismatched_observation")
        bars = _bars(five, asof)
        checks = context["checks"]
        fast, slow, hi, lo = (_number(checks[k]) for k in
                            ("ema9_15m","ema21_15m","prior_high","prior_low"))
        if not 0 < lo < hi or min(fast,slow) <= 0:
            raise ValueError("invalid_levels")
        trend = context["hour_trend"]
        if type(trend) is not int or trend not in (-1,0,1):
            raise ValueError("invalid_trend")
        o,h,l,c = bars[-1]
        previous = bars[-2][3]
        e9 = ema([r[3] for r in bars],9)
        # Pullback to EMA zone, followed by directional close.
        pull_long = trend == 1 and fast > slow and l <= fast + .15*atr and l >= slow - .25*atr and c > max(o,e9,previous)
        pull_short = trend == -1 and fast < slow and h >= fast - .15*atr and h <= slow + .25*atr and c < min(o,e9,previous)
        # Rejection near a prior range edge, not an unrestricted countertrend entry.
        width = hi-lo
        buffer = min(.35*atr,.15*width)
        valid_range = context.get("regime",{}).get("trend") == "range_or_weak" and width >= atr
        range_long = valid_range and lo-buffer <= l <= lo+buffer and lo < c < lo+.4*width and c > max(o,previous)
        range_short = valid_range and hi-buffer <= h <= hi+buffer and hi-.4*width < c < hi and c < min(o,previous)
        # Require both locally available aggressive flow and depth, plus price movement.
        features = weighted["features"]
        flow, depth = features.get("flow"), features.get("depth")
        momentum = 0
        if flow is not None and depth is not None:
            flow,depth = _number(flow),_number(depth)
            if not -1 <= flow <= 1 or not -1 <= depth <= 1:
                raise ValueError("invalid_flow_feature")
            if flow >= .7 and depth >= .25 and c > max(o,previous,e9) and c-o >= .15*atr:
                momentum = 1
            elif flow <= -.7 and depth <= -.25 and c < min(o,previous,e9) and o-c >= .15*atr:
                momentum = -1
        direction = lambda a,b: 1 if a and not b else -1 if b and not a else 0
        return dict(candidates=dict(ema_pullback=direction(pull_long,pull_short),
                    range_reversion=direction(range_long,range_short),flow_momentum=momentum),
                    reason="observed",execution_eligible=False)
    except (KeyError,TypeError,ValueError,ArithmeticError):
        return dict(candidates=empty,reason="invalid_or_stale_input",execution_eligible=False)

def shadow_decision(five, market):
    """Combine original candidates and new hypotheses without changing the engine."""
    from btc_v2_research.adaptive_entry import evaluate, select_shadow
    context, weighted = market["context"], market["weighted"]
    additional = produce(five,context,weighted)
    evidence = evaluate(weighted["features"])
    merged = dict(context, candidates={**context.get("candidates",{}), **additional["candidates"]})
    decision = select_shadow(merged,evidence)
    if additional["reason"] != "observed":
        decision = dict(side=0,strategy=None,qualifying_strategies=[],allocation="0",reason=additional["reason"],execution_eligible=False)
    return dict(decision=decision,evidence=evidence,additional=additional,execution_eligible=False)
