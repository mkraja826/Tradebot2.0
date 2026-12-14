"""Independent offline Swing Continuation policy. No execution authority."""
from dataclasses import dataclass
from math import floor
from .contracts import EntryPlan, Decision, Position, finite, tick_floor, tick_ceil

FAMILY = "mark_swing_continuation"
VERSION = "gold-v23-swing-continuation.1"
EPS = 1e-8

@dataclass(frozen=True)
class SwingSetup:
    side: int
    entry: float
    atr: float
    ema9: float
    ema21: float
    adx: float
    prior_macd: float
    macd: float
    prior_close: float
    close: float
    old_impulse: float
    old_retracement: float
    impulse: float
    retracement: float
    target: float
    swing_revision: int
    failed_revision: int | None = None

@dataclass(frozen=True)
class SwingUpdate:
    mark: float
    close: float
    atr: float
    bars: int
    best_close: float
    favorable_extreme: float
    ema9: float
    ema21: float
    prior_macd: float
    macd: float
    bars_since_extreme: int
    invalidated: bool = False
    new_impulse: bool = False
    next_target: float | None = None
    nearer_target: float | None = None
    costs_per_unit: float | None = None

def plan(x: SwingSetup, *, tick: float, contract_units: float,
         risk_budget_usd: float, max_contracts: int, costs_per_unit: float) -> EntryPlan | None:
    """Completed-bar inputs; thresholds are uncalibrated research hypotheses."""
    s=x.side
    positive=(x.entry,x.atr,x.ema9,x.ema21,x.prior_close,x.close,x.old_impulse,
              x.old_retracement,x.impulse,x.retracement,x.target,tick,contract_units,risk_budget_usd)
    if (type(s) is not int or s not in (1,-1) or not finite(*positive,x.adx,x.prior_macd,x.macd,costs_per_unit)
        or min(positive)<=0 or not 22<=x.adx<=100 or costs_per_unit<0
        or type(max_contracts) is not int or max_contracts<1
        or type(x.swing_revision) is not int or x.swing_revision<1):
        return None
    if x.failed_revision is not None and (type(x.failed_revision) is not int or
            x.failed_revision<1 or x.swing_revision<=x.failed_revision):
        return None
    a=x.atr
    if not (s*(x.impulse-x.old_impulse)>0 and s*(x.retracement-x.old_retracement)>0
        and s*(x.old_impulse-x.old_retracement)>0 and s*(x.impulse-x.retracement)>0
        and s*(x.prior_close-x.impulse)<=0 and s*(x.close-x.impulse)>=.1*a-EPS
        and s*(x.close-x.prior_close)>0 and s*(x.ema9-x.ema21)>0
        and s*x.macd>0 and s*(x.macd-x.prior_macd)>0):
        return None
    # Reject late/chased entries rather than treating every momentum move as fresh.
    if (s*(x.entry-x.impulse)<0 or
        max(s*(x.entry-x.impulse),s*(x.entry-x.ema9),s*(x.close-x.impulse),
            s*(x.close-x.ema9))>1.5*a+EPS):
        return None
    rounding=tick_floor if s==1 else tick_ceil
    stop=rounding(x.retracement-s*.3*a,tick)
    target=rounding(x.target,tick)
    risk=s*(x.entry-stop)+costs_per_unit
    reward=s*(target-x.entry)-costs_per_unit
    if min(stop,target)<=0 or s*(x.entry-stop)<tick-EPS or risk<=0 or reward<=0 or reward/risk<1.5:
        return None
    unit_risk=risk*contract_units
    if not finite(unit_risk) or unit_risk<=0:
        return None
    capacity=risk_budget_usd/unit_risk
    if not finite(capacity):
        return None
    q=min(max_contracts,floor(capacity))
    if q<1 or not finite(q*unit_risk,q*contract_units*reward) or q*unit_risk>risk_budget_usd+EPS:
        return None
    return EntryPlan(FAMILY,VERSION,s,x.entry,stop,target,a,q,q*unit_risk,
                     q*contract_units*reward,costs_per_unit)

def manage(pos: Position, m: SwingUpdate, *, tick: float) -> Decision:
    """One advisory action per observation; only the originating policy manages."""
    p=pos.plan
    s=p.side
    def hold(reason):
        return Decision("maintain",reason)
    if p.family!=FAMILY or p.version!=VERSION or type(s) is not int or s not in (1,-1):
        return hold("strategy_ownership_mismatch")
    cost=p.costs_per_unit if m.costs_per_unit is None else m.costs_per_unit
    prices=(pos.fill,pos.current_stop,pos.current_target,p.stop,p.target,m.mark,m.close,
            m.atr,m.best_close,m.favorable_extreme,m.ema9,m.ema21,tick)
    if (not finite(*prices,m.macd,m.prior_macd,cost) or min(prices)<=0 or cost<0
        or type(m.bars) is not int or m.bars<1 or type(m.bars_since_extreme) is not int
        or not 0<=m.bars_since_extreme<=m.bars or type(pos.extensions) is not int or pos.extensions<0
        or type(m.invalidated) is not bool or type(m.new_impulse) is not bool
        or s*(m.best_close-m.close)<-EPS or s*(m.favorable_extreme-m.best_close)<-EPS):
        return hold("invalid_or_incomplete_evidence")
    if s*(pos.current_stop-p.stop)<-EPS:
        return hold("existing_stop_loosened_review")
    if not (s*(m.mark-pos.current_stop)>0 and s*(pos.current_target-m.mark)>0):
        return hold("existing_bracket_crossed_reconcile")
    risk=s*(pos.fill-p.stop)
    if risk<=0 or s*(p.target-pos.fill)<=0:
        return hold("invalid_fill_risk")
    progress=s*(m.close-pos.fill)
    best=max(0.,s*(m.best_close-pos.fill))
    fading=s*(m.macd-m.prior_macd)<0
    aligned=s*(m.ema9-m.ema21)>0
    momentum=aligned and s*m.macd>0 and s*(m.macd-m.prior_macd)>0
    if m.invalidated:
        return Decision("close","swing_structure_invalidated")
    if not aligned and s*m.macd<=0 and s*(m.close-m.ema21)<0:
        return Decision("close","confirmed_momentum_reversal")
    if fading and best>=risk and best-progress>=.65*risk and s*(m.close-m.ema9)<0:
        return Decision("close","momentum_exhaustion_giveback")
    if m.bars>=6 and m.bars_since_extreme>=5 and best<.3*risk:
        return Decision("close","swing_time_exit_no_followthrough")
    # Chandelier based on favorable completed-bar extremes, not pullback swings.
    levels=[]
    rounding=tick_floor if s==1 else tick_ceil
    if best>=.65*risk:
        levels.append(rounding(m.favorable_extreme-s*(1.4 if fading else 2.)*m.atr,tick))
    if best>=risk:
        be_round=tick_ceil if s==1 else tick_floor
        levels.append(be_round(pos.fill+s*cost,tick))
    eligible=[v for v in levels if v>0 and s*(v-pos.current_stop)>=tick-EPS
              and s*(m.mark-v)>=tick-EPS and s*(m.close-v)>=tick-EPS
              and s*(pos.current_target-v)>=tick-EPS]
    if eligible:
        return Decision("update_stop","momentum_chandelier_or_cost_breakeven",stop=max(eligible,key=lambda v:s*v))
    dist=s*(pos.current_target-pos.fill)
    if (momentum and m.new_impulse and dist>0 and pos.extensions<2
        and s*(pos.current_stop-pos.fill)>=cost-EPS and progress>=.7*dist
        and m.next_target is not None and finite(m.next_target) and m.next_target>0):
        target=rounding(m.next_target,tick)
        if s*(target-pos.current_target)>=tick-EPS and s*(target-m.mark)>=tick-EPS:
            return Decision("update_target","confirmed_impulse_target_extension",target=target)
    if fading and best>=.65*risk and m.nearer_target is not None and finite(m.nearer_target) and m.nearer_target>0:
        target=rounding(m.nearer_target,tick)
        if (s*(pos.current_target-target)>=tick-EPS and s*(target-m.mark)>=tick-EPS
            and s*(target-m.close)>=tick-EPS and s*(target-pos.current_stop)>=tick-EPS
            and s*(target-pos.fill)>cost):
            return Decision("update_target","momentum_decay_nearer_structure",target=target)
    return hold("no_new_swing_management_action")
