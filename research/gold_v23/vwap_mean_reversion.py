"""Offline VWAP mean reversion policy, not registered with the runtime.

Input trades must be actual venue prints, not mark-price pseudo-volume.
Thresholds are uncalibrated research hypotheses. No execution authority.
"""
from dataclasses import dataclass
from math import floor, sqrt
from .contracts import EntryPlan, Decision, Position, finite, tick_floor, tick_ceil

FAMILY="mark_vwap_mean_reversion"
VERSION="gold-v23-vwap-mean-reversion.1"
EPS=1e-8

@dataclass(frozen=True)
class TradePrint:
    timestamp: int
    price: float
    units: float

@dataclass(frozen=True)
class Vwap:
    anchor: int
    boundary: int
    value: float
    sigma: float
    volume: float

def from_trades(trades, *, anchor: int, boundary: int) -> Vwap|None:
    """Volume-weighted mean and population deviation from supplied trade prints.
    Session coverage, deduplication and venue identity are adapter responsibilities.
    Boundary is exclusive; prints at or after it are rejected.
    """
    if type(anchor) is not int or type(boundary) is not int or not 0<=anchor<boundary:
        return None
    weight=mean=m2=0.
    last=anchor
    for t in trades:
        if (not isinstance(t,TradePrint) or type(t.timestamp) is not int
            or not last<=t.timestamp<boundary or not finite(t.price,t.units)
            or min(t.price,t.units)<=0):
            return None
        last=t.timestamp
        total=weight+t.units
        if not finite(total) or total<=0:
            return None
        delta=t.price-mean
        mean+=delta*t.units/total
        m2+=t.units*delta*(t.price-mean)
        weight=total
        if not finite(mean,m2,weight):
            return None
    if weight<=0 or mean<=0:
        return None
    return Vwap(anchor,boundary,mean,sqrt(max(0.,m2/weight)),weight)

def valid_vwap(v):
    return (isinstance(v,Vwap) and type(v.anchor) is int and type(v.boundary) is int
            and 0<=v.anchor<v.boundary and finite(v.value,v.sigma,v.volume)
            and v.value>0 and v.sigma>=0 and v.volume>0)

def sequential(prior,current):
    return (valid_vwap(prior) and valid_vwap(current)
            and prior.anchor==current.anchor and prior.boundary<current.boundary
            and current.volume>=prior.volume)

@dataclass(frozen=True)
class ReversionSetup:
    side: int
    entry: float
    prior_vwap: Vwap
    vwap: Vwap
    atr: float
    prior_atr: float
    adx: float
    prior_rsi: float
    rsi: float
    prior_low: float
    prior_high: float
    prior_close: float
    open: float
    high: float
    low: float
    close: float
    spread: float
    revision: int
    failed_revision: int|None=None

@dataclass(frozen=True)
class ReversionPlan(EntryPlan):
    anchor: int
    boundary: int
    reversal_extreme: float
    original_vwap: float
    revision: int

@dataclass(frozen=True)
class ReversionUpdate:
    mark: float
    close: float
    vwap: Vwap
    prior_vwap: Vwap
    atr: float
    adx: float
    prior_rsi: float
    rsi: float
    spread: float
    bars: int
    best_close: float
    bars_since_progress: int
    adverse_streak: int
    recovery_swing: float|None=None
    costs_per_unit: float|None=None

def plan(x: ReversionSetup, *, tick: float, contract_units: float,
         risk_budget_usd: float, max_contracts: int,
         costs_per_unit: float) -> ReversionPlan|None:
    """Completed-bar rejection and reclaim in a non-trending regime."""
    s=x.side
    vals=(x.entry,x.atr,x.prior_atr,x.prior_low,x.prior_high,x.prior_close,
          x.open,x.high,x.low,x.close,tick,contract_units,risk_budget_usd)
    if (type(s) is not int or s not in (1,-1) or not sequential(x.prior_vwap,x.vwap)
        or not finite(*vals,x.adx,x.prior_rsi,x.rsi,x.spread,costs_per_unit)
        or min(vals)<=0 or not 0<=x.adx<=22 or not 0<=x.prior_rsi<=100
        or not 0<=x.rsi<=100 or x.spread<0 or costs_per_unit<0
        or not x.prior_low<=x.prior_close<=x.prior_high
        or not x.low<=min(x.open,x.close)<=max(x.open,x.close)<=x.high
        or type(x.revision) is not int or x.revision<1
        or type(max_contracts) is not int or max_contracts<1):
        return None
    if x.failed_revision is not None and (type(x.failed_revision) is not int
        or x.failed_revision<1 or x.revision<=x.failed_revision):
        return None
    a=x.atr
    v=x.vwap
    pv=x.prior_vwap
    if (min(v.sigma,pv.sigma)<=0 or abs(v.value-pv.value)>.15*a
        or a>1.3*x.prior_atr or x.spread>.2*a):
        return None
    prior_band=pv.value-s*1.5*pv.sigma
    band=v.value-s*1.5*v.sigma
    extreme=x.prior_low if s==1 else x.prior_high
    current_extreme=x.low if s==1 else x.high
    span=x.high-x.low
    # No new adverse extreme; require reclaim, directional body and RSI recovery.
    if (s*(x.prior_close-prior_band)>0 or s*(extreme-prior_band)>0
        or s*(current_extreme-extreme)<=0 or s*(x.close-band)<=0
        or s*(x.close-x.prior_close)<.1*a-EPS or span<=0
        or s*(x.close-x.open)<.5*span-EPS
        or (x.prior_rsi>35 if s==1 else x.prior_rsi<65)
        or s*(x.rsi-x.prior_rsi)<3
        or s*(x.entry-band)<0 or abs(x.entry-x.close)>.35*a
        or s*(v.value-x.entry)<.7*a):
        return None
    rounding=tick_floor if s==1 else tick_ceil
    stop=rounding(extreme-s*max(.25*a,1.5*x.spread,tick),tick)
    target=rounding(v.value-s*.1*a,tick)
    gross=s*(target-x.entry)
    risk=s*(x.entry-stop)+costs_per_unit
    net=gross-costs_per_unit
    if (min(stop,target)<=0 or s*(x.entry-stop)<tick-EPS
        or risk<=0 or gross<2*costs_per_unit-EPS or net<=0 or net/risk<1.3):
        return None
    unit=risk*contract_units
    if not finite(unit) or unit<=0 or not finite(risk_budget_usd/unit):
        return None
    q=min(max_contracts,floor(risk_budget_usd/unit))
    if q<1 or not finite(q*unit,q*contract_units*net) or q*unit>risk_budget_usd+EPS:
        return None
    return ReversionPlan(FAMILY,VERSION,s,x.entry,stop,target,a,q,q*unit,
                         q*contract_units*net,costs_per_unit,v.anchor,v.boundary,
                         extreme,v.value,x.revision)

def manage(pos: Position,m: ReversionUpdate,*,tick: float)->Decision:
    """Manage only VWAP-owned positions; never chase equilibrium away."""
    p=pos.plan
    def hold(reason):
        return Decision("maintain",reason)
    if not isinstance(p,ReversionPlan) or p.family!=FAMILY or p.version!=VERSION or type(p.side) is not int or p.side not in (1,-1):
        return hold("strategy_ownership_mismatch")
    s=p.side
    cost=p.costs_per_unit if m.costs_per_unit is None else m.costs_per_unit
    vals=(pos.fill,pos.current_stop,pos.current_target,p.stop,p.target,p.atr,
          p.reversal_extreme,p.original_vwap,m.mark,m.close,m.atr,m.best_close,tick)
    if (not valid_vwap(m.vwap) or not finite(*vals,cost,m.adx,m.prior_rsi,m.rsi,m.spread)
        or min(vals)<=0 or cost<0 or m.spread<0 or not 0<=m.adx<=100
        or not 0<=m.prior_rsi<=100 or not 0<=m.rsi<=100
        or m.vwap.boundary<=p.boundary or type(m.bars) is not int or m.bars<1
        or type(m.bars_since_progress) is not int or not 0<=m.bars_since_progress<=m.bars
        or type(m.adverse_streak) is not int or not 0<=m.adverse_streak<=m.bars
        or s*(m.best_close-m.close)<-EPS):
        return hold("invalid_or_incomplete_evidence")
    if s*(pos.current_stop-p.stop)<-EPS:
        return hold("existing_stop_loosened_review")
    if not (s*(m.mark-pos.current_stop)>0 and s*(pos.current_target-m.mark)>0):
        return hold("existing_bracket_crossed_reconcile")
    risk=s*(pos.fill-p.stop)
    dist=s*(p.target-pos.fill)
    if risk<=0 or dist<=0 or s*(pos.fill-p.reversal_extreme)<=0:
        return hold("invalid_fill_geometry")
    if m.vwap.anchor!=p.anchor:
        if m.vwap.anchor>p.anchor:
            return Decision("close","vwap_session_reset")
        return hold("invalid_session_evidence")
    if not sequential(m.prior_vwap,m.vwap) or m.prior_vwap.boundary<p.boundary:
        return hold("invalid_vwap_sequence")
    progress=s*(m.close-pos.fill)
    best=max(0.,s*(m.best_close-pos.fill))
    slope=s*(m.vwap.value-m.prior_vwap.value)
    rsi_fading=s*(m.rsi-m.prior_rsi)<0
    # Structural failure, hostile trend and equilibrium exits precede amendments.
    if s*(m.close-p.reversal_extreme)<=-.05*m.atr:
        return Decision("close","reversal_extreme_failed")
    if m.adx>=25 and slope<=-.15*m.atr and m.adverse_streak>=2 and rsi_fading:
        return Decision("close","adverse_trend_acceleration")
    if m.adverse_streak>=2 and rsi_fading and best>=.5*dist and best-progress>=.5*risk:
        return Decision("close","reversion_profit_giveback")
    rounding=tick_floor if s==1 else tick_ceil
    equilibrium=rounding(m.vwap.value-s*.1*m.atr,tick)
    if s*(equilibrium-m.mark)<=0 or s*(equilibrium-m.close)<=0:
        return Decision("close","equilibrium_reached")
    if s*(equilibrium-pos.fill)<2*cost-EPS or s*(equilibrium-pos.fill)<=cost:
        return Decision("close","equilibrium_reward_eroded")
    if m.bars>=12 or (m.bars>=6 and m.bars_since_progress>=4 and best<.25*dist):
        return Decision("close","reversion_time_exit")
    # Contract target toward current equilibrium, never extend beyond original
    # or current target. This intentionally differs from momentum strategies.
    gap=max(tick,1.5*m.spread)
    if (s*(pos.current_target-equilibrium)>=tick-EPS
        and s*(equilibrium-m.mark)>=gap-EPS and s*(equilibrium-m.close)>=gap-EPS
        and s*(equilibrium-pos.current_stop)>=tick-EPS):
        return Decision("update_target","vwap_equilibrium_contraction",target=equilibrium)
    levels=[]
    swing=m.recovery_swing
    if (best>=.3*dist and swing is not None and finite(swing) and swing>0
        and s*(swing-p.reversal_extreme)>0):
        mult=.2 if best>=.7*dist else .4
        levels.append(rounding(swing-s*max(mult*m.atr,1.5*m.spread,tick),tick))
    if best>=.6*dist:
        be_round=tick_ceil if s==1 else tick_floor
        levels.append(be_round(pos.fill+s*cost,tick))
    eligible=[v for v in levels if v>0 and s*(v-pos.current_stop)>=tick-EPS
              and s*(m.mark-v)>=gap-EPS and s*(m.close-v)>=gap-EPS
              and s*(pos.current_target-v)>=tick-EPS]
    if eligible:
        return Decision("update_stop","recovery_swing_or_cost_breakeven",stop=max(eligible,key=lambda v:s*v))
    return hold("no_new_reversion_management_action")
