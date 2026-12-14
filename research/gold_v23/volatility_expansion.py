"""Offline Volatility Expansion policy; independent of other strategies.

All numeric thresholds are research hypotheses. No broker or execution authority.
Width, ATR, range, momentum and cycle identity must be derived from completed
observations by a future integration adapter.
"""
from dataclasses import dataclass
from math import floor
from .contracts import EntryPlan, Decision, Position, finite, tick_floor, tick_ceil

FAMILY = "mark_volatility_expansion"
VERSION = "gold-v23-volatility-expansion.1"
EPS = 1e-8


@dataclass(frozen=True)
class ExpansionSetup:
    side: int
    entry: float
    compression_low: float
    compression_high: float
    prior_atr: float
    atr: float
    prior_band_width: float
    band_width: float
    compression_percentile: float
    squeeze_bars: int
    prior_close: float
    open: float
    high: float
    low: float
    close: float
    directional_momentum: float
    spread: float
    cycle_revision: int
    failed_revision: int | None = None
    next_barrier: float | None = None


@dataclass(frozen=True)
class ExpansionPlan(EntryPlan):
    compression_low: float
    compression_high: float
    cycle_revision: int
    entry_band_width: float
    entry_spread: float


@dataclass(frozen=True)
class ExpansionUpdate:
    mark: float
    close: float
    atr: float
    band_width: float
    prior_band_width: float
    directional_momentum: float
    spread: float
    bars: int
    best_close: float
    favorable_extreme: float
    contraction_streak: int
    bars_since_progress: int
    fresh_expansion: bool = False
    next_barrier: float | None = None
    nearer_barrier: float | None = None
    costs_per_unit: float | None = None


def plan(x: ExpansionSetup, *, tick: float, contract_units: float,
         risk_budget_usd: float, max_contracts: int,
         costs_per_unit: float) -> ExpansionPlan | None:
    """Estimate net target economics before planning any hypothetical entry.

    costs_per_unit must include estimated round-trip commissions, adverse
    execution costs and applicable funding. Spread is separately observed for
    geometry; it must not be counted twice in the caller's cost estimate.
    """
    s = x.side
    vals = (x.entry,x.compression_low,x.compression_high,x.prior_atr,x.atr,
            x.prior_band_width,x.band_width,x.prior_close,x.open,x.high,x.low,
            x.close,tick,contract_units,risk_budget_usd)
    if (type(s) is not int or s not in (1,-1) or
        not finite(*vals,x.compression_percentile,x.directional_momentum,x.spread,costs_per_unit)
        or min(vals)<=0 or x.compression_low>=x.compression_high
        or not x.low<=min(x.open,x.close)<=max(x.open,x.close)<=x.high
        or not 0<=x.compression_percentile<=100 or x.spread<0 or costs_per_unit<0
        or type(x.squeeze_bars) is not int or x.squeeze_bars<3
        or type(x.cycle_revision) is not int or x.cycle_revision<1
        or type(max_contracts) is not int or max_contracts<1):
        return None
    if x.failed_revision is not None and (type(x.failed_revision) is not int
        or x.failed_revision<1 or x.cycle_revision<=x.failed_revision):
        return None
    a=x.atr
    width=x.compression_high-x.compression_low
    edge=x.compression_high if s==1 else x.compression_low
    span=x.high-x.low
    wick=x.high-x.close if s==1 else x.close-x.low
    # Both compression and subsequent expansion must be evidenced.
    if (x.compression_percentile>25 or x.band_width<1.25*x.prior_band_width
        or a<1.2*x.prior_atr or not x.compression_low<=x.prior_close<=x.compression_high
        or span<1.1*a or s*(x.close-x.open)<.6*span-EPS or wick>.25*span+EPS
        or s*(x.close-edge)<.15*a-EPS or s*x.directional_momentum<=0
        or x.spread>.2*a or s*(x.entry-edge)<=0
        or s*(x.entry-edge)>1.0*a+EPS or abs(x.entry-x.close)>.5*a+EPS):
        return None
    # Stop is outside the compression range with a spread/volatility buffer.
    # Never inflate the target solely to make fees affordable.
    rounding=tick_floor if s==1 else tick_ceil
    anchor=x.compression_low if s==1 else x.compression_high
    stop=rounding(anchor-s*max(.25*a,1.5*x.spread,tick),tick)
    projected=edge+s*min(2*width,3*a)
    if x.next_barrier is not None:
        if not finite(x.next_barrier) or s*(x.next_barrier-x.entry)<=0:
            return None
        projected=min(projected,x.next_barrier) if s==1 else max(projected,x.next_barrier)
    target=rounding(projected,tick)
    gross_reward=s*(target-x.entry)
    risk=s*(x.entry-stop)+costs_per_unit
    reward=gross_reward-costs_per_unit
    # Cost floor: target must cover estimated costs and leave a material net reward.
    if (min(stop,target)<=0 or s*(x.entry-stop)<tick-EPS or risk<=0
        or gross_reward<2*costs_per_unit-EPS or reward<=0 or reward/risk<1.3):
        return None
    unit=risk*contract_units
    if not finite(unit) or unit<=0 or not finite(risk_budget_usd/unit):
        return None
    q=min(max_contracts,floor(risk_budget_usd/unit))
    if q<1 or not finite(q*unit,q*contract_units*reward) or q*unit>risk_budget_usd+EPS:
        return None
    return ExpansionPlan(FAMILY,VERSION,s,x.entry,stop,target,a,q,q*unit,
                         q*contract_units*reward,costs_per_unit,x.compression_low,
                         x.compression_high,x.cycle_revision,x.band_width,x.spread)


def manage(pos: Position, m: ExpansionUpdate, *, tick: float) -> Decision:
    """One advisory action; expansion-specific trailing, targets and exit rules."""
    p=pos.plan
    def hold(reason):
        return Decision("maintain",reason)
    if not isinstance(p,ExpansionPlan) or p.family!=FAMILY or p.version!=VERSION or type(p.side) is not int or p.side not in (1,-1):
        return hold("strategy_ownership_mismatch")
    s=p.side
    cost=p.costs_per_unit if m.costs_per_unit is None else m.costs_per_unit
    vals=(pos.fill,pos.current_stop,pos.current_target,p.stop,p.target,p.atr,
          p.compression_low,p.compression_high,p.entry_band_width,
          m.mark,m.close,m.atr,m.band_width,m.prior_band_width,m.best_close,m.favorable_extreme,tick)
    if (not finite(*vals,cost,m.spread,m.directional_momentum) or min(vals)<=0
        or p.compression_low>=p.compression_high or cost<0 or m.spread<0
        or type(m.bars) is not int or m.bars<1
        or type(m.contraction_streak) is not int or not 0<=m.contraction_streak<=m.bars
        or type(m.bars_since_progress) is not int or not 0<=m.bars_since_progress<=m.bars
        or type(m.fresh_expansion) is not bool or type(pos.extensions) is not int or pos.extensions<0
        or s*(m.best_close-m.close)<-EPS or s*(m.favorable_extreme-m.best_close)<-EPS
        or (m.contraction_streak>0 and m.band_width>=m.prior_band_width)):
        return hold("invalid_or_incomplete_evidence")
    if s*(pos.current_stop-p.stop)<-EPS:
        return hold("existing_stop_loosened_review")
    if not (s*(m.mark-pos.current_stop)>0 and s*(pos.current_target-m.mark)>0):
        return hold("existing_bracket_crossed_reconcile")
    edge=p.compression_high if s==1 else p.compression_low
    risk=s*(pos.fill-p.stop)
    if risk<=0 or s*(pos.fill-edge)<=0 or s*(p.target-pos.fill)<=0:
        return hold("invalid_fill_geometry")
    best=max(0.,s*(m.best_close-pos.fill))
    progress=s*(m.close-pos.fill)
    contracting=m.band_width<.9*m.prior_band_width or m.atr<.8*p.atr
    aligned=s*m.directional_momentum>0
    expanding=m.band_width>=1.15*m.prior_band_width and m.atr>=p.atr and aligned
    # Exit takes precedence over amendments.
    if s*(m.close-edge)<=-.2*m.atr:
        return Decision("close","compression_range_reentry")
    if not aligned and progress<=0:
        return Decision("close","expansion_direction_failed")
    if m.contraction_streak>=2 and contracting and (not aligned or best-progress>=.5*risk):
        return Decision("close","volatility_collapse_exit")
    if m.bars>=4 and m.bars_since_progress>=3 and best<.35*risk:
        return Decision("close","expansion_time_exit_no_followthrough")
    # Volatility-dependent trailing; a larger ATR never loosens existing protection.
    rounding=tick_floor if s==1 else tick_ceil
    levels=[]
    if best>=.5*risk:
        mult=1.1 if contracting else 1.8 if expanding else 1.4
        distance=max(mult*m.atr,1.5*m.spread,tick)
        levels.append(rounding(m.favorable_extreme-s*distance,tick))
    if best>=.9*risk:
        be_round=tick_ceil if s==1 else tick_floor
        levels.append(be_round(pos.fill+s*cost,tick))
    gap=max(tick,1.5*m.spread)
    eligible=[v for v in levels if v>0 and s*(v-pos.current_stop)>=tick-EPS
              and s*(m.mark-v)>=gap-EPS and s*(m.close-v)>=gap-EPS
              and s*(pos.current_target-v)>=tick-EPS]
    if eligible:
        return Decision("update_stop","expansion_volatility_trailing_or_breakeven",stop=max(eligible,key=lambda v:s*v))
    # Extend only with a fresh expansion, protected estimated costs and reasonable geometry.
    dist=s*(pos.current_target-pos.fill)
    if (expanding and m.fresh_expansion and pos.extensions<2 and dist>0
        and progress>=.7*dist and s*(pos.current_stop-pos.fill)>=cost-EPS
        and m.spread<=.2*m.atr):
        raw=pos.current_target+s*min(m.atr,p.atr)
        if m.next_barrier is not None:
            if not finite(m.next_barrier) or m.next_barrier<=0:
                return hold("invalid_target_evidence")
            raw=min(raw,m.next_barrier) if s==1 else max(raw,m.next_barrier)
        target=rounding(raw,tick)
        if s*(target-pos.current_target)>=tick-EPS and s*(target-m.mark)>=gap-EPS:
            return Decision("update_target","renewed_expansion_target_extension",target=target)
    # A contracting market can justify a nearer attainable target, never a fee-only target.
    if contracting and m.nearer_barrier is not None and finite(m.nearer_barrier) and m.nearer_barrier>0:
        target=rounding(m.nearer_barrier,tick)
        if (s*(pos.current_target-target)>=tick-EPS and s*(target-m.mark)>=gap-EPS
            and s*(target-m.close)>=gap-EPS and s*(target-pos.current_stop)>=tick-EPS
            and s*(target-pos.fill)>cost and s*(target-pos.fill)>=2*cost-EPS):
            return Decision("update_target","contraction_nearer_profitable_target",target=target)
    return hold("no_new_expansion_management_action")
