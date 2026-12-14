"""Offline opening-range research policy, no order or runtime authority.

Reference windows are hypotheses, NOT exchange trading hours. Session holiday
and venue availability must be verified by the future adapter. UTC epochs and
IANA time zones avoid hard-coded DST offsets. All candles are completed 5m bars.
"""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo
from math import floor
from .contracts import EntryPlan, Decision, Position, finite, tick_floor, tick_ceil

FAMILY="mark_opening_range_breakout"
VERSION="gold-v23-opening-range-breakout.1"
EPS=1e-8
STEP=300
# Explicit reference anchors, configurable in future replay, not venue hours.
ANCHORS={"asia":("Asia/Tokyo",9,0),
         "london":("Europe/London",8,0),
         "new_york":("America/New_York",8,20)}

@dataclass(frozen=True)
class Session:
    name: str
    local_date: date
    start: int
    range_end: int
    entry_cutoff: int
    exit_cutoff: int

def session(name: str, day: date, *, minutes: int=15, holidays=())->Session|None:
    """Weekday local reference window; supplied holidays exclude that local date."""
    if (name not in ANCHORS or type(day) is not date or type(minutes) is not int
        or minutes not in (15,30) or day.weekday()>=5 or day in holidays):
        return None
    zone,hour,minute=ANCHORS[name]
    dt=datetime.combine(day,time(hour,minute),ZoneInfo(zone))
    start=int(dt.timestamp())
    return Session(name,day,start,start+60*minutes,start+90*60,start+180*60)

def valid_session(w):
    if not isinstance(w,Session):
        return False
    minutes=(w.range_end-w.start)//60
    return w==session(w.name,w.local_date,minutes=minutes)

@dataclass(frozen=True)
class Bar:
    end: int
    open: float
    high: float
    low: float
    close: float

def valid_bar(b):
    return (isinstance(b,Bar) and type(b.end) is int and b.end%STEP==0
            and finite(b.open,b.high,b.low,b.close)
            and 0<b.low<=min(b.open,b.close)<=max(b.open,b.close)<=b.high)

@dataclass(frozen=True)
class OpeningRange:
    window: Session
    low: float
    high: float

def opening_range(w: Session,bars,*,as_of: int)->OpeningRange|None:
    """No partial, missing, duplicate or post-window bars; exact 5m coverage."""
    if not valid_session(w) or type(as_of) is not int or as_of<w.range_end:
        return None
    bars=tuple(bars)
    ends=tuple(range(w.start+STEP,w.range_end+1,STEP))
    if len(bars)!=len(ends) or not all(valid_bar(b) for b in bars):
        return None
    if tuple(b.end for b in bars)!=ends:
        return None
    lo=min(b.low for b in bars)
    hi=max(b.high for b in bars)
    return OpeningRange(w,lo,hi) if hi>lo else None

@dataclass(frozen=True)
class OrbSetup:
    side: int
    entry: float
    range: OpeningRange
    prior: Bar
    breakout: Bar
    acceptance: Bar
    as_of: int
    atr: float
    vwap: float
    momentum: float
    spread: float
    revision: int
    failed_revision: int|None=None
    relative_volume: float|None=None
    next_barrier: float|None=None

@dataclass(frozen=True)
class OrbPlan(EntryPlan):
    window: Session
    range_low: float
    range_high: float
    signal_boundary: int
    revision: int

@dataclass(frozen=True)
class OrbUpdate:
    now: int
    boundary: int
    mark: float
    close: float
    atr: float
    vwap: float
    momentum: float
    spread: float
    bars: int
    best_close: float
    inside_streak: int
    bars_since_progress: int
    accepted_swing: float|None=None
    new_breakout_confirmed: bool=False
    next_barrier: float|None=None
    nearer_barrier: float|None=None
    costs_per_unit: float|None=None

def plan(x: OrbSetup,*,tick: float,contract_units: float,risk_budget_usd: float,
         max_contracts: int,costs_per_unit: float)->OrbPlan|None:
    s=x.side
    r=x.range
    if not isinstance(r,OpeningRange) or not valid_session(r.window):
        return None
    w=r.window
    vals=(x.entry,r.low,r.high,x.atr,x.vwap,tick,contract_units,risk_budget_usd)
    if (type(s) is not int or s not in (1,-1) or not finite(*vals,x.momentum,x.spread,costs_per_unit)
        or min(vals)<=0 or r.low>=r.high or costs_per_unit<0 or x.spread<0
        or type(x.as_of) is not int or type(x.revision) is not int or x.revision<1
        or type(max_contracts) is not int or max_contracts<1
        or not all(valid_bar(b) for b in (x.prior,x.breakout,x.acceptance))):
        return None
    if x.failed_revision is not None and (type(x.failed_revision) is not int
        or x.failed_revision<1 or x.revision<=x.failed_revision):
        return None
    if x.relative_volume is not None and (not finite(x.relative_volume) or x.relative_volume<1.2):
        return None
    b,c=x.breakout,x.acceptance
    if not (w.range_end<=x.prior.end and b.end==x.prior.end+STEP
        and c.end==b.end+STEP and c.end<=x.as_of<w.entry_cutoff
        and x.as_of-c.end<STEP):
        return None
    a=x.atr
    width=r.high-r.low
    edge=r.high if s==1 else r.low
    span=b.high-b.low
    wick=b.high-b.close if s==1 else b.close-b.low
    # Close outside the frozen range, then require a subsequent accepted close.
    if (not .8*a<=width<=4*a or not r.low<=x.prior.close<=r.high
        or span<=0 or s*(b.close-b.open)<.6*span-EPS or wick>.25*span+EPS
        or s*(b.close-edge)<.15*a-EPS or s*(c.close-edge)<.15*a-EPS
        or s*((c.low if s==1 else c.high)-edge)<-.2*a
        or s*(x.entry-x.vwap)<=0 or s*x.momentum<=0 or x.spread>.2*a
        or not 0<s*(x.entry-edge)<=.8*a+EPS or abs(x.entry-c.close)>.35*a+EPS):
        return None
    rounding=tick_floor if s==1 else tick_ceil
    # SL inside the opening range, buffered by ATR and spread.
    stop=rounding(edge-s*max(.35*a,1.5*x.spread,tick),tick)
    raw=edge+s*1.5*width
    if x.next_barrier is not None:
        if not finite(x.next_barrier) or s*(x.next_barrier-x.entry)<=0:
            return None
        raw=min(raw,x.next_barrier) if s==1 else max(raw,x.next_barrier)
    target=rounding(raw,tick)
    gross=s*(target-x.entry)
    risk=s*(x.entry-stop)+costs_per_unit
    net=gross-costs_per_unit
    if (min(stop,target)<=0 or not r.low<stop<r.high
        or s*(x.entry-stop)<tick-EPS or risk<=0 or gross<2*costs_per_unit-EPS
        or net<=0 or net/risk<1.5):
        return None
    unit=risk*contract_units
    if not finite(unit) or unit<=0 or not finite(risk_budget_usd/unit):
        return None
    q=min(max_contracts,floor(risk_budget_usd/unit))
    if q<1 or not finite(q*unit,q*contract_units*net) or q*unit>risk_budget_usd+EPS:
        return None
    return OrbPlan(FAMILY,VERSION,s,x.entry,stop,target,a,q,q*unit,
                   q*contract_units*net,costs_per_unit,w,r.low,r.high,c.end,x.revision)

def manage(pos: Position,m: OrbUpdate,*,tick: float)->Decision:
    """Frozen session identity and range; one research proposal per observation."""
    p=pos.plan
    def hold(reason):
        return Decision("maintain",reason)
    if not isinstance(p,OrbPlan) or p.family!=FAMILY or p.version!=VERSION or type(p.side) is not int or p.side not in (1,-1):
        return hold("strategy_ownership_mismatch")
    s=p.side
    cost=p.costs_per_unit if m.costs_per_unit is None else m.costs_per_unit
    vals=(pos.fill,pos.current_stop,pos.current_target,p.stop,p.target,p.atr,
          p.range_low,p.range_high,m.mark,m.close,m.atr,m.vwap,m.best_close,tick)
    if (not valid_session(p.window) or not finite(*vals,cost,m.momentum,m.spread)
        or min(vals)<=0 or p.range_low>=p.range_high or cost<0 or m.spread<0
        or type(m.now) is not int or type(m.boundary) is not int or m.boundary%STEP
        or not p.signal_boundary<m.boundary<=m.now
        or type(m.bars) is not int or m.bars<1 or m.bars!=(m.boundary-p.signal_boundary)//STEP
        or type(m.inside_streak) is not int or not 0<=m.inside_streak<=m.bars
        or type(m.bars_since_progress) is not int or not 0<=m.bars_since_progress<=m.bars
        or type(pos.extensions) is not int or pos.extensions<0
        or type(m.new_breakout_confirmed) is not bool or s*(m.best_close-m.close)<-EPS):
        return hold("invalid_or_incomplete_evidence")
    if s*(pos.current_stop-p.stop)<-EPS:
        return hold("existing_stop_loosened_review")
    if not (s*(m.mark-pos.current_stop)>0 and s*(pos.current_target-m.mark)>0):
        return hold("existing_bracket_crossed_reconcile")
    risk=s*(pos.fill-p.stop)
    edge=p.range_high if s==1 else p.range_low
    if risk<=0 or s*(p.target-pos.fill)<=0 or s*(pos.fill-edge)<=0:
        return hold("invalid_fill_geometry")
    # Time-based exit remains tied to entry session, including overlap.
    if m.now>=p.window.exit_cutoff:
        return Decision("close","opening_session_cutoff")
    if m.now-m.boundary>=STEP:
        return hold("stale_completed_bar")
    if (m.inside_streak>0 and s*(m.close-edge)>0) or (m.inside_streak==0 and s*(m.close-edge)<0):
        return hold("inconsistent_range_acceptance")
    best=max(0.,s*(m.best_close-pos.fill))
    progress=s*(m.close-pos.fill)
    aligned=s*m.momentum>0 and s*(m.close-m.vwap)>0
    if s*(m.close-edge)<=-.25*m.atr or m.inside_streak>=2:
        return Decision("close","opening_range_failure")
    if not aligned and best>=risk and best-progress>=.6*risk:
        return Decision("close","opening_momentum_giveback")
    if m.bars>=4 and m.bars_since_progress>=3 and best<.3*risk:
        return Decision("close","opening_no_followthrough")
    rounding=tick_floor if s==1 else tick_ceil
    gap=max(tick,1.5*m.spread)
    levels=[]
    if best>=.6*risk and m.inside_streak==0:
        levels.append(edge-s*.15*m.atr)
        swing=m.accepted_swing
        if swing is not None and finite(swing) and swing>0 and s*(swing-edge)>=0:
            levels.append(swing-s*max(.25*m.atr,gap))
    if best>=risk:
        be_round=tick_ceil if s==1 else tick_floor
        levels.append(be_round(pos.fill+s*cost,tick))
    candidates=[rounding(v,tick) for v in levels if finite(v)]
    eligible=[v for v in candidates if v>0 and s*(v-pos.current_stop)>=tick-EPS
              and s*(m.mark-v)>=gap-EPS and s*(m.close-v)>=gap-EPS
              and s*(pos.current_target-v)>=tick-EPS]
    if eligible:
        return Decision("update_stop","opening_accepted_structure_trail",stop=max(eligible,key=lambda v:s*v))
    dist=s*(pos.current_target-pos.fill)
    remaining=p.window.exit_cutoff-m.now
    if (remaining>30*60 and aligned and m.new_breakout_confirmed
        and m.spread<=.2*m.atr and pos.extensions<2 and dist>0
        and progress>=.7*dist and s*(pos.current_stop-pos.fill)>=cost-EPS):
        raw=pos.current_target+s*.5*(p.range_high-p.range_low)
        if m.next_barrier is not None:
            if not finite(m.next_barrier) or m.next_barrier<=0:
                return hold("invalid_target_evidence")
            raw=min(raw,m.next_barrier) if s==1 else max(raw,m.next_barrier)
        target=rounding(raw,tick)
        if s*(target-pos.current_target)>=tick-EPS and s*(target-m.mark)>=gap-EPS and s*(target-m.close)>=gap-EPS:
            return Decision("update_target","opening_range_projection_extension",target=target)
    near=m.nearer_barrier
    if (remaining<=30*60 or not aligned) and near is not None and finite(near) and near>0:
        target=rounding(near,tick)
        if (s*(pos.current_target-target)>=tick-EPS and s*(target-m.mark)>=gap-EPS
            and s*(target-m.close)>=gap-EPS and s*(target-pos.current_stop)>=tick-EPS
            and s*(target-pos.fill)>cost and s*(target-pos.fill)>=2*cost-EPS):
            return Decision("update_target","opening_session_nearer_target",target=target)
    return hold("no_new_opening_range_action")
