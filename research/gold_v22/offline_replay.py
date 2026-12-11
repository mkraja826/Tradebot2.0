"""Research-only fixed-horizon quote diagnostic, not the Gold execution engine.
Caller must establish feed provenance, timestamp semantics and coverage first.
No broker access, sizing, leverage, stop/target or adaptive management simulation.
"""
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from decimal import Decimal, localcontext

D = Decimal
FAMILIES = frozenset(("mark_trend_pullback", "mark_swing_continuation",
    "mark_structure_breakout", "mark_volatility_expansion",
    "mark_vwap_mean_reversion", "mark_opening_range_breakout"))


@dataclass(frozen=True)
class Signal:
    family: str
    direction: str
    closed_at: int


@dataclass(frozen=True)
class Quote:
    ts: int
    bid: Decimal
    ask: Decimal


def shadow_signals(observation):
    """Read the existing worker's persisted v22_shadow evidence for replay."""
    if (not isinstance(observation,dict) or observation.get('symbol')!='XAUTUSD'
            or observation.get('environment')!='demo' or observation.get('mode')!='shadow'
            or observation.get('execution_eligible') is not False
            or observation.get('execution_effect')!='none'):
        raise ValueError('invalid_shadow_observation')
    out=[]
    for row in observation['signals']:
        if row.get('status')!='candidate' or row.get('mode')=='paused':continue
        if (row.get('family') not in FAMILIES or row.get('direction') not in ('LONG','SHORT')
                or type(row.get('closed_at')) is not int or row['closed_at']%300
                or row.get('execution_eligible') is not False):
            raise ValueError('invalid_shadow_signal')
        out.append(Signal(row['family'],row['direction'],row['closed_at']))
    return out


def replay(signals, quotes, *, start, end, horizon, max_lag, fee_bps,
           slippage_bps, funding_cost_bps, inputs_verified=False):
    """One independent diagnostic per family/bar; window [start, end).

    Use first quote strictly after signal, then first quote at/after entry plus
    horizon. Both must be in-window and within max_lag. Cross the spread at both
    ends; fees and slippage are per side, funding cost is a signed scenario.
    Overlapping observations are NOT a portfolio simulation. No promotion use.
    """
    if inputs_verified is not True:
        return dict(status="input_provenance_unverified", observations=[],
                    execution_effect="none")
    if (any(type(v) is not int for v in (start,end,horizon,max_lag))
            or start >= end or horizon <= 0 or max_lag <= 0):
        raise ValueError("invalid_window")
    for v in (fee_bps, slippage_bps, funding_cost_bps):
        if not isinstance(v,D) or not v.is_finite():
            raise ValueError("invalid_cost")
    if fee_bps < 0 or slippage_bps < 0 or slippage_bps >= 10000:
        raise ValueError("invalid_cost")
    qs = tuple(quotes)
    for q in qs:
        if (type(q.ts) is not int or not all(isinstance(x,D) and x.is_finite()
                for x in (q.bid,q.ask)) or not 0 < q.bid <= q.ask):
            raise ValueError("invalid_quote")
    times = [q.ts for q in qs]
    if any(a >= b for a,b in zip(times,times[1:])):
        raise ValueError("unordered_or_duplicate_quotes")
    unique = {}
    for s in signals:
        if (s.family not in FAMILIES or s.direction not in ("LONG","SHORT")
                or type(s.closed_at) is not int or s.closed_at % 300):
            raise ValueError("invalid_signal")
        if start <= s.closed_at < end:
            unique.setdefault((s.closed_at,s.family),set()).add(s.direction)
    observations = []
    with localcontext() as ctx:
        ctx.prec = 40
        slip = slippage_bps / D(10000)
        for (ts,family), directions in sorted(unique.items()):
            row = dict(family=family, closed_at=ts, net_return_bps=None)
            if len(directions) != 1:
                observations.append(dict(row,status="conflicting_direction")); continue
            direction = next(iter(directions))
            row["direction"] = direction
            i = bisect_right(times,ts)
            if i == len(qs) or times[i] >= end or times[i]-ts > max_lag:
                observations.append(dict(row,status="entry_quote_missing")); continue
            entry = qs[i]
            target = entry.ts+horizon
            j = bisect_left(times,target)
            if j == len(qs) or times[j] >= end or times[j]-target > max_lag:
                observations.append(dict(row,status="exit_quote_missing")); continue
            exit = qs[j]
            if direction == "LONG":
                p0,p1 = entry.ask*(1+slip),exit.bid*(1-slip)
                gross = (p1-p0)/p0*10000
            else:
                p0,p1 = entry.bid*(1-slip),exit.ask*(1+slip)
                gross = (p0-p1)/p0*10000
            fees = fee_bps*(1+p1/p0)
            observations.append(dict(row,status="observed",entry_ts=entry.ts,
                exit_ts=exit.ts, gross_return_bps=str(gross),
                net_return_bps=str(gross-fees-funding_cost_bps)))
    return dict(status="research_only", method="fixed_horizon_quote_diagnostic",
                execution_effect="none", observations=observations)
