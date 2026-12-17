"""M18 offline Gold macro context: bounded advisory score adjustments only.

Inputs are caller-supplied point-in-time observations; no network, broker or
orders. Signs and weights are research hypotheses, not causal estimates.
Missing/stale/future observations contribute zero; never gate a strategy.
"""
from dataclasses import dataclass
from .contracts import finite

VERSION="gold-v23-macro.1"
# Changes measured over one hour; DXY percentage, yields in percentage points.
# Scale: 0.25% DXY, 5 basis points yield move; clip each signal to [-1,1].
WEIGHTS={"dxy":.40,"us2y":.15,"us10y":.25,"event":.20}
# Max directional score points and event uncertainty penalty points.
SUITABILITY={
    "mark_trend_pullback":(8.,2.),
    "mark_swing_continuation":(9.,3.),
    "mark_structure_breakout":(7.,3.),
    "mark_volatility_expansion":(6.,2.),
    "mark_vwap_mean_reversion":(4.,5.),
    "mark_opening_range_breakout":(7.,3.),
}
# Positive surprise in these series is hypothesized bearish for gold;
# higher unemployment is the opposite. FOMC speeches are event-risk only.
SIGNS={"cpi":-1,"core_cpi":-1,"pce":-1,"core_pce":-1,"nfp":-1,
       "unemployment":1,"retail_sales":-1,"gdp":-1,"fomc_rate":-1}
KINDS=set(SIGNS)|{"fomc_statement","fed_speech","fomc_minutes"}

def clip(x,lo=-1.,hi=1.):
    return min(hi,max(lo,x))

@dataclass(frozen=True)
class Point:
    value: float
    observed_at: int
    available_at: int

@dataclass(frozen=True)
class Move:
    prior: Point
    current: Point
    source: str

@dataclass(frozen=True)
class Event:
    event_id: str
    kind: str
    scheduled_at: int
    known_at: int
    importance: str="high"
    released_at: int|None=None
    actual_available_at: int|None=None
    actual: float|None=None
    consensus: float|None=None
    consensus_available_at: int|None=None
    surprise_scale: float|None=None

@dataclass(frozen=True)
class MacroSnapshot:
    as_of: int
    dxy: Move|None=None
    us2y: Move|None=None
    us10y: Move|None=None
    events: tuple[Event,...]|None=None
    # Separately dated published observations. Used only for exact ranking ties.
    daily_bias: int|None=None

@dataclass(frozen=True)
class MacroContext:
    as_of: int
    direction: float
    coverage: float
    confidence: float
    event_risk: float
    calendar_known: bool
    signals: tuple[tuple[str,float],...]
    diagnostics: tuple[str,...]
    version: str=VERSION

@dataclass(frozen=True)
class Adjustment:
    family: str
    side: int
    directional_points: float
    event_penalty_points: float
    score_delta: int

def _time(x):
    return type(x) is int and x>=0

def _point(p,now):
    return (isinstance(p,Point) and finite(p.value) and _time(p.observed_at)
            and _time(p.available_at) and p.observed_at<=p.available_at<=now)

def _move(m,now,kind):
    if m is None:
        return None,"missing"
    if (not isinstance(m,Move) or not isinstance(m.source,str) or not m.source.strip()
        or not _point(m.prior,now) or not _point(m.current,now)):
        return None,"invalid_or_future"
    a,b=m.prior,m.current
    if not 3300<=b.observed_at-a.observed_at<=3900:
        return None,"wrong_horizon"
    if now-b.observed_at>1800:
        return None,"stale"
    if kind=="dxy":
        if min(a.value,b.value)<=0:
            return None,"invalid_value"
        change=(b.value/a.value-1)*100/.25
    else:
        # Yield input is percentage points, e.g. 4.25 -> 4.30 = +5bp.
        change=(b.value-a.value)/.05
    if not finite(change):
        return None,"invalid_value"
    return clip(-change),None

def _event_valid(ev,now):
    return (isinstance(ev,Event) and isinstance(ev.event_id,str) and bool(ev.event_id.strip())
            and isinstance(ev.kind,str) and ev.kind in KINDS
            and _time(ev.scheduled_at) and _time(ev.known_at)
            and ev.known_at<=min(now,ev.scheduled_at)
            and ev.importance in ("high","medium","low"))

def _event_signal(ev,now):
    if ev.kind not in SIGNS:
        return None
    if (not _time(ev.released_at) or not _time(ev.actual_available_at)
        or not _time(ev.consensus_available_at)
        or not ev.known_at<=ev.consensus_available_at<ev.released_at
        or not ev.known_at<=ev.released_at<=ev.actual_available_at<=now
        or now-ev.released_at>=3600
        or not finite(ev.actual,ev.consensus,ev.surprise_scale)
        or ev.surprise_scale<=0):
        return None
    z=(ev.actual-ev.consensus)/ev.surprise_scale
    if not finite(z):
        return None
    return SIGNS[ev.kind]*clip(z)*(1-(now-ev.released_at)/3600)

def evaluate(snapshot,*,as_of:int)->MacroContext:
    """Point-in-time evaluation; future data cannot leak into historical scores."""
    if not _time(as_of):
        raise ValueError("invalid_as_of")
    if not isinstance(snapshot,MacroSnapshot) or snapshot.as_of!=as_of or not _time(snapshot.as_of):
        return MacroContext(as_of,0.,0.,0.,0.,False,(),("missing_or_mismatched_snapshot",))
    signals={}
    diag=[]
    for kind in ("dxy","us2y","us10y"):
        try:
            signal,reason=_move(getattr(snapshot,kind),as_of,kind)
        except (ArithmeticError,TypeError,ValueError):
            signal,reason=None,"invalid_value"
        if reason:
            diag.append(kind+":"+reason)
        else:
            signals[kind]=signal
    risk=0.
    known=type(snapshot.events) is tuple
    if not known:
        diag.append("calendar:missing_or_invalid")
    else:
        groups={}
        for ev in snapshot.events:
            if not _event_valid(ev,as_of):
                diag.append("calendar:invalid_or_future_event")
                continue
            groups.setdefault(ev.event_id,[]).append(ev)
        event_signals=[]
        for eid,items in sorted(groups.items()):
            if any(ev!=items[0] for ev in items):
                diag.append("calendar:conflicting_event:"+eid)
                continue
            ev=items[0]
            # Event risk uses known schedule and confirmed release time, never
            # reads an unreleased actual or assumes a surprise direction.
            importance={"high":1.,"medium":.5,"low":.2}[ev.importance]
            delta=ev.scheduled_at-as_of
            if -900<=delta<=1800:
                risk=max(risk,importance*(1-delta/3600 if delta>=0 else 1+delta/1800))
            if (_time(ev.released_at) and _time(ev.actual_available_at)
                and ev.known_at<=ev.released_at<=ev.actual_available_at<=as_of
                and as_of-ev.released_at<=900):
                risk=max(risk,importance*(1-(as_of-ev.released_at)/1800))
            try:
                signal=_event_signal(ev,as_of)
            except (ArithmeticError,TypeError,ValueError):
                signal=None
            if signal is not None:
                event_signals.append((ev.released_at,eid,signal*importance))
            elif ev.kind in SIGNS and ev.actual is not None:
                diag.append("event:unavailable_or_expired_surprise:"+eid)
        # Latest eligible release only: simultaneous releases are averaged to
        # avoid arbitrary ID ordering or double-counting correlated reports.
        if event_signals:
            newest=max(t for t,_,_ in event_signals)
            vals=[v for t,_,v in event_signals if t==newest]
            signals["event"]=sum(vals)/len(vals)
    direction=sum(WEIGHTS[k]*v for k,v in signals.items())
    coverage=sum(WEIGHTS[k] for k in signals)
    # Absolute net directional evidence: opposing signals cancel; absent data
    # is not reweighted. This is confidence strength, NOT a win probability.
    return MacroContext(as_of,clip(direction),clip(coverage,0,1),clip(abs(direction),0,1),
                        clip(risk,0,1),known,tuple(sorted(signals.items())),tuple(sorted(diag)))

def adjustment(ctx:MacroContext,family:str,side:int)->Adjustment:
    if (family not in SUITABILITY or type(side) is not int or side not in (-1,1)
        or not isinstance(ctx,MacroContext) or not finite(ctx.direction,ctx.event_risk)
        or not -1<=ctx.direction<=1 or not 0<=ctx.event_risk<=1):
        raise ValueError("invalid_macro_adjustment")
    directional,uncertainty=SUITABILITY[family]
    points=side*ctx.direction*directional
    penalty=ctx.event_risk*uncertainty
    return Adjustment(family,side,points,penalty,round(clip(points-penalty,-10,10)*100))

