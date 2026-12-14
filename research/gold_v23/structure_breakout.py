"""Independent Structure Breakout research policy; no execution authority."""
from dataclasses import dataclass
from math import floor
from .contracts import EntryPlan, Decision, Position, finite, tick_floor, tick_ceil

FAMILY="mark_structure_breakout"
VERSION="gold-v23-structure-breakout.1"
EPS=1e-8

@dataclass(frozen=True)
class Bar:
    open: float
    high: float
    low: float
    close: float
    boundary: int

def valid_bar(b):
    return (isinstance(b,Bar) and finite(b.open,b.high,b.low,b.close)
            and 0<b.low<=min(b.open,b.close)<=max(b.open,b.close)<=b.high
            and type(b.boundary) is int and b.boundary>0)

@dataclass(frozen=True)
class BreakoutSetup:
    side: int
    entry: float
    range_low: float
    range_high: float
    atr: float
    prior_atr: float
    prior_close: float
    breakout: Bar
    revision: int
    mode: str="direct"
    retest: Bar|None=None
    relative_volume: float|None=None
    next_barrier: float|None=None
    failed_revision: int|None=None

@dataclass(frozen=True)
class BreakoutPlan(EntryPlan):
    range_low: float
    range_high: float
    mode: str
    revision: int

@dataclass(frozen=True)
class BreakoutUpdate:
    mark: float
    close: float
    atr: float
    bars: int
    best_close: float
    accepted_bars: int
    inside_streak: int
    rejection_confirmed: bool=False
    consolidation_low: float|None=None
    consolidation_high: float|None=None
    consolidation_break_confirmed: bool=False
    nearer_barrier: float|None=None
    costs_per_unit: float|None=None

def plan(x: BreakoutSetup, *, tick: float, contract_units: float,
         risk_budget_usd: float, max_contracts: int, costs_per_unit: float) -> BreakoutPlan|None:
    """Use completed breakout/retest bars; defaults are replay hypotheses."""
    s=x.side
    vals=(x.entry,x.range_low,x.range_high,x.atr,x.prior_atr,x.prior_close,
          tick,contract_units,risk_budget_usd)
    if (type(s) is not int or s not in (1,-1) or not finite(*vals,costs_per_unit)
        or min(vals)<=0 or x.range_high<=x.range_low or costs_per_unit<0
        or type(max_contracts) is not int or max_contracts<1
        or type(x.revision) is not int or x.revision<1
        or x.mode not in ("direct","retest") or not valid_bar(x.breakout)):
        return None
    if x.failed_revision is not None and (type(x.failed_revision) is not int
         or x.failed_revision<1 or x.revision<=x.failed_revision):
        return None
    if x.relative_volume is not None and (not finite(x.relative_volume) or x.relative_volume<1.2):
        return None
    b=x.breakout
    level=x.range_high if s==1 else x.range_low
    a=x.atr
    width=x.range_high-x.range_low
    wick=b.high-b.close if s==1 else b.close-b.low
    span=b.high-b.low
    if (not x.range_low<=x.prior_close<=x.range_high or width<1.5*a
        or a<1.1*x.prior_atr or span<=0 or s*(b.close-level)<.15*a-EPS
        or s*(b.close-b.open)<.6*span-EPS or wick>.25*span+EPS):
        return None
    anchor=level
    last=b
    if x.mode=="retest":
        r=x.retest
        if not valid_bar(r) or r.boundary<=b.boundary:
            return None
        extreme=r.low if s==1 else r.high
        if (abs(extreme-level)>.25*a+EPS or s*(r.close-level)<.1*a-EPS
            or s*(r.close-r.open)<=0):
            return None
        anchor=min(level,extreme) if s==1 else max(level,extreme)
        last=r
    elif x.retest is not None:
        return None
    if (s*(x.entry-level)<=0 or s*(x.entry-level)>.8*a+EPS
        or abs(x.entry-last.close)>.5*a+EPS):
        return None
    rounding=tick_floor if s==1 else tick_ceil
    stop=rounding(anchor-s*.35*a,tick)
    raw=level+s*width
    if x.next_barrier is not None:
        if not finite(x.next_barrier) or s*(x.next_barrier-x.entry)<=0:
            return None
        raw=min(raw,x.next_barrier) if s==1 else max(raw,x.next_barrier)
    target=rounding(raw,tick)
    risk=s*(x.entry-stop)+costs_per_unit
    reward=s*(target-x.entry)-costs_per_unit
    if min(stop,target)<=0 or s*(x.entry-stop)<tick-EPS or risk<=0 or reward<=0 or reward/risk<1.5:
        return None
    unit=risk*contract_units
    if not finite(unit) or unit<=0 or not finite(risk_budget_usd/unit):
        return None
    q=min(max_contracts,floor(risk_budget_usd/unit))
    if q<1 or not finite(q*unit,q*contract_units*reward) or q*unit>risk_budget_usd+EPS:
        return None
    return BreakoutPlan(FAMILY,VERSION,s,x.entry,stop,target,a,q,q*unit,
                        q*contract_units*reward,costs_per_unit,x.range_low,x.range_high,x.mode,x.revision)

def manage(pos: Position, m: BreakoutUpdate, *, tick: float) -> Decision:
    """Original range is immutable in the plan. One advisory action per update."""
    p=pos.plan
    def hold(reason):
        return Decision("maintain",reason)
    if not isinstance(p,BreakoutPlan) or p.family!=FAMILY or p.version!=VERSION or type(p.side) is not int or p.side not in (1,-1):
        return hold("strategy_ownership_mismatch")
    s=p.side
    cost=p.costs_per_unit if m.costs_per_unit is None else m.costs_per_unit
    vals=(pos.fill,pos.current_stop,pos.current_target,p.stop,p.target,p.range_low,p.range_high,
          m.mark,m.close,m.atr,m.best_close,tick)
    if (not finite(*vals,cost) or min(vals)<=0 or p.range_high<=p.range_low or cost<0
        or type(m.bars) is not int or m.bars<1
        or type(m.accepted_bars) is not int or not 0<=m.accepted_bars<=m.bars
        or type(m.inside_streak) is not int or not 0<=m.inside_streak<=m.bars
        or m.accepted_bars+m.inside_streak>m.bars
        or type(pos.extensions) is not int or pos.extensions<0
        or type(m.rejection_confirmed) is not bool or type(m.consolidation_break_confirmed) is not bool
        or s*(m.best_close-m.close)<-EPS):
        return hold("invalid_or_incomplete_evidence")
    level=p.range_high if s==1 else p.range_low
    if (m.inside_streak>0 and s*(m.close-level)>0) or (m.inside_streak==0 and s*(m.close-level)<0):
        return hold("inconsistent_range_acceptance")
    if s*(pos.current_stop-p.stop)<-EPS:
        return hold("existing_stop_loosened_review")
    if not (s*(m.mark-pos.current_stop)>0 and s*(pos.current_target-m.mark)>0):
        return hold("existing_bracket_crossed_reconcile")
    risk=s*(pos.fill-p.stop)
    if risk<=0 or s*(p.target-pos.fill)<=0 or s*(pos.fill-level)<=0:
        return hold("invalid_fill_geometry")
    best=max(0.,s*(m.best_close-pos.fill))
    progress=s*(m.close-pos.fill)
    # Failure is defined against the originating range, not generic trend direction.
    if s*(m.close-level)<=-.25*m.atr or m.inside_streak>=2:
        return Decision("close","failed_breakout_range_reentry")
    if m.rejection_confirmed and best>=.75*risk and best-progress>=.6*risk:
        return Decision("close","breakout_rejection_giveback")
    if m.bars>=5 and (m.accepted_bars<2 or best<.3*risk):
        return Decision("close","breakout_time_exit_no_acceptance")
    rounding=tick_floor if s==1 else tick_ceil
    levels=[]
    if m.accepted_bars>=2 and best>=.5*risk:
        levels.append(level-s*.15*m.atr)
    if m.accepted_bars>=2 and best>=risk:
        be_round=tick_ceil if s==1 else tick_floor
        levels.append(be_round(pos.fill+s*cost,tick))
    lo,hi=m.consolidation_low,m.consolidation_high
    valid_range=(lo is not None and hi is not None and finite(lo,hi)
                 and 0<lo<hi and s*((lo if s==1 else hi)-level)>=0)
    accepted_break=(valid_range and m.consolidation_break_confirmed
                    and s*(m.close-(hi if s==1 else lo))>=.1*m.atr-EPS)
    if accepted_break and m.accepted_bars>=2:
        levels.append((lo if s==1 else hi)-s*.2*m.atr)
    candidates=[rounding(v,tick) for v in levels if finite(v)]
    eligible=[v for v in candidates if v>0 and s*(v-pos.current_stop)>=tick-EPS
              and s*(m.mark-v)>=tick-EPS and s*(m.close-v)>=tick-EPS
              and s*(pos.current_target-v)>=tick-EPS]
    if eligible:
        return Decision("update_stop","accepted_breakout_structural_stop",stop=max(eligible,key=lambda v:s*v))
    dist=s*(pos.current_target-pos.fill)
    if (accepted_break and m.accepted_bars>=2 and not m.rejection_confirmed
        and pos.extensions<2 and dist>0 and progress>=.7*dist
        and s*(pos.current_stop-pos.fill)>=cost-EPS):
        raw=(hi if s==1 else lo)+s*(hi-lo)
        target=rounding(raw,tick)
        if s*(target-pos.current_target)>=tick-EPS and s*(target-m.mark)>=tick-EPS:
            return Decision("update_target","new_consolidation_measured_move",target=target)
    near=m.nearer_barrier
    if m.rejection_confirmed and near is not None and finite(near) and near>0:
        target=rounding(near,tick)
        if (s*(pos.current_target-target)>=tick-EPS and s*(target-m.mark)>=tick-EPS
            and s*(target-m.close)>=tick-EPS and s*(target-pos.current_stop)>=tick-EPS
            and s*(target-pos.fill)>cost):
            return Decision("update_target","breakout_rejection_nearer_barrier",target=target)
    return hold("no_new_breakout_management_action")
