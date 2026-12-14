"""M15: offline, strategy-owned profit retention analytics.

Fixed-quantity, single-entry/single-exit research episodes only. Inputs must
come from verified fills and chronological executable-side quote observations.
No execution, broker or database dependencies. Thresholds are research priors.
"""
from dataclasses import dataclass, replace
from .contracts import EntryPlan, Position, Decision, finite, tick_floor, tick_ceil
from .arbitration import REGISTRY

VERSION="gold-v23-profit-retention.1"
EPS=1e-8
OWNERS={family:version for family,version,_,_ in REGISTRY}

@dataclass(frozen=True)
class RetentionPolicy:
    activation_r: float
    retained_fraction: float
    giveback_fraction: float

# Different strategy horizons merit different protection suggestions.
POLICIES=dict(zip(OWNERS,(
    RetentionPolicy(1.0,.40,.45),
    RetentionPolicy(.9,.50,.40),
    RetentionPolicy(.85,.50,.40),
    RetentionPolicy(.75,.60,.35),
    RetentionPolicy(.65,.65,.30),
    RetentionPolicy(.8,.55,.35),
)))

@dataclass(frozen=True)
class Episode:
    trade_id: str
    plan: EntryPlan
    fill: float
    contract_units: float
    opened_at: int
    entry_fee_usd: float
    initial_risk_usd: float
    last_at: int
    samples: int=0
    mfe_usd: float=0.
    mae_usd: float=0.
    peak_net_usd: float|None=None
    current_net_usd: float|None=None
    last_exit_price: float|None=None
    last_exit_cost_usd: float|None=None
    last_funding_usd: float|None=None
    closed: bool=False
    realized_net_usd: float|None=None
    exit_reason: str|None=None

    @property
    def units(self):
        return self.plan.contracts*self.contract_units

@dataclass(frozen=True)
class Quote:
    timestamp: int
    bid: float
    ask: float
    estimated_exit_cost_usd: float
    funding_paid_usd: float=0.

@dataclass(frozen=True)
class ExitFill:
    timestamp: int
    price: float
    exit_fee_usd: float
    funding_paid_usd: float
    reason: str

@dataclass(frozen=True)
class Metrics:
    trade_id: str
    family: str
    version: str
    samples: int
    closed: bool
    mfe_usd: float
    mae_usd: float
    peak_net_usd: float|None
    net_usd: float|None
    giveback_usd: float|None
    capture_fraction: float|None
    giveback_fraction: float|None
    net_r: float|None
    exit_reason: str|None

def open_episode(trade_id:str,plan:EntryPlan,*,fill:float,contract_units:float,
                 opened_at:int,entry_fee_usd:float,environment:str,
                 symbol:str)->Episode:
    if environment!="delta_india_demo" or symbol!="XAUTUSD":
        raise ValueError("demo_gold_only")
    if (not isinstance(plan,EntryPlan) or plan.family not in OWNERS
        or plan.version!=OWNERS[plan.family] or type(plan.side) is not int
        or plan.side not in (-1,1) or type(plan.contracts) is not int or plan.contracts<1
        or not isinstance(trade_id,str) or not trade_id.strip()
        or type(opened_at) is not int or opened_at<0
        or not finite(fill,contract_units,entry_fee_usd,plan.entry,plan.stop,plan.target,
                      plan.costs_per_unit,plan.risk_usd,plan.atr,plan.net_reward_usd)
        or min(fill,contract_units,plan.entry,plan.stop,plan.target,plan.risk_usd,plan.atr,
               plan.net_reward_usd)<=0 or min(entry_fee_usd,plan.costs_per_unit)<0
        or plan.side*(plan.entry-plan.stop)<=0 or plan.side*(plan.target-plan.entry)<=0
        or plan.side*(fill-plan.stop)<=0 or plan.side*(plan.target-fill)<=0):
        raise ValueError("invalid_episode")
    units=plan.contracts*contract_units
    # Fill-relative stop risk with at least the known entry fee. Planning
    # cost includes round-trip estimate; avoid adding entry fee twice.
    risk=plan.side*(fill-plan.stop)*units+max(plan.costs_per_unit*units,entry_fee_usd)
    if not finite(units,risk) or units<=0 or risk<=0:
        raise ValueError("invalid_episode_risk")
    return Episode(trade_id,plan,fill,contract_units,opened_at,entry_fee_usd,risk,opened_at)

def observe(ep:Episode,q:Quote)->Episode:
    """Mark a full-position exit at bid for longs / ask for shorts.
    Gross excursions include observed price movement from actual fill only.
    Net peak uses each observation's contemporaneous costs, not hindsight.
    Funding is signed (positive paid; negative received); exit costs nonnegative.
    """
    if (ep.closed or not isinstance(q,Quote) or type(q.timestamp) is not int
        or q.timestamp<=ep.last_at or not finite(q.bid,q.ask,q.estimated_exit_cost_usd,q.funding_paid_usd)
        or not 0<q.bid<=q.ask or q.estimated_exit_cost_usd<0):
        raise ValueError("invalid_or_nonmonotonic_quote")
    px=q.bid if ep.plan.side==1 else q.ask
    gross=ep.plan.side*(px-ep.fill)*ep.units
    net=gross-ep.entry_fee_usd-q.estimated_exit_cost_usd-q.funding_paid_usd
    if not finite(gross,net):
        raise ValueError("nonfinite_pnl")
    return replace(ep,last_at=q.timestamp,samples=ep.samples+1,
        mfe_usd=max(ep.mfe_usd,gross),mae_usd=max(ep.mae_usd,-gross),
        peak_net_usd=net if ep.peak_net_usd is None else max(ep.peak_net_usd,net),
        current_net_usd=net,last_exit_price=px,last_exit_cost_usd=q.estimated_exit_cost_usd,
        last_funding_usd=q.funding_paid_usd)

def close_episode(ep:Episode,x:ExitFill)->Episode:
    """Actual terminal fill is included in excursions; no hypothetical exit fee
    or extra spread deduction at close. A close is final, no partial fills.
    """
    if (ep.closed or not isinstance(x,ExitFill) or type(x.timestamp) is not int
        or x.timestamp<ep.last_at or not finite(x.price,x.exit_fee_usd,x.funding_paid_usd)
        or x.price<=0 or x.exit_fee_usd<0 or not isinstance(x.reason,str) or not x.reason.strip()):
        raise ValueError("invalid_exit_fill")
    gross=ep.plan.side*(x.price-ep.fill)*ep.units
    net=gross-ep.entry_fee_usd-x.exit_fee_usd-x.funding_paid_usd
    if not finite(gross,net):
        raise ValueError("nonfinite_pnl")
    return replace(ep,last_at=x.timestamp,closed=True,realized_net_usd=net,
        current_net_usd=net,peak_net_usd=net if ep.peak_net_usd is None else max(ep.peak_net_usd,net),
        mfe_usd=max(ep.mfe_usd,gross),mae_usd=max(ep.mae_usd,-gross),
        last_exit_price=x.price,last_exit_cost_usd=x.exit_fee_usd,
        last_funding_usd=x.funding_paid_usd,exit_reason=x.reason)

def metrics(ep:Episode)->Metrics:
    net=ep.current_net_usd
    peak=ep.peak_net_usd
    # Negative capture is meaningful (profit turned into loss). Ratios are
    # undefined if no positive net peak; no fabricated 0% efficiency.
    giveback=None if peak is None or net is None else max(0.,peak-net)
    capture=net/peak if net is not None and peak is not None and peak>EPS else None
    giveback_fraction=giveback/peak if giveback is not None and peak is not None and peak>EPS else None
    return Metrics(ep.trade_id,ep.plan.family,ep.plan.version,ep.samples,ep.closed,
        ep.mfe_usd,ep.mae_usd,peak,net,giveback,capture,giveback_fraction,
        None if net is None else net/ep.initial_risk_usd,ep.exit_reason)

@dataclass(frozen=True)
class Protection:
    status: str
    trade_id: str
    family: str
    suggested_stop: float|None=None
    estimated_locked_net_usd: float|None=None
    execution_effect: str="none"

def protection(ep:Episode,pos:Position,*,timestamp:int,mark:float,tick:float,
               minimum_gap:float,strategy_decision:Decision)->Protection:
    """Advisory stop proposal only, following originating strategy decision.

    Never override its exit or amendment, widen SL, change TP, or cross
    executable-side quote/mark/target. Caller must verify exchange order state.
    No promise of locked profit: gaps, slippage and changing funding can differ.
    """
    def result(status,stop=None,locked=None):
        return Protection(status,ep.trade_id,ep.plan.family,stop,locked)
    if (ep.closed or not isinstance(pos,Position) or pos.plan!=ep.plan
        or not finite(pos.fill) or abs(pos.fill-ep.fill)>EPS):
        return result("ownership_or_episode_mismatch")
    if (not isinstance(strategy_decision,Decision) or strategy_decision.action!="maintain"
        or strategy_decision.reason!= {
            "mark_trend_pullback":"no_new_pullback_management_action",
            "mark_swing_continuation":"no_new_swing_management_action",
            "mark_structure_breakout":"no_new_breakout_management_action",
            "mark_volatility_expansion":"no_new_expansion_management_action",
            "mark_vwap_mean_reversion":"no_new_reversion_management_action",
            "mark_opening_range_breakout":"no_new_opening_range_action",
        }.get(ep.plan.family)
        or strategy_decision.stop is not None or strategy_decision.target is not None):
        return result("originating_strategy_priority")
    if (type(timestamp) is not int or timestamp!=ep.last_at or ep.samples<2
        or not finite(mark,tick,minimum_gap,pos.current_stop,pos.current_target,
                      ep.last_exit_price,ep.last_exit_cost_usd,ep.last_funding_usd,
                      ep.current_net_usd,ep.peak_net_usd)
        or min(mark,tick,pos.current_stop,pos.current_target)<=0 or minimum_gap<0):
        return result("missing_or_stale_evidence")
    s=ep.plan.side
    gap=max(tick,minimum_gap)
    px=ep.last_exit_price
    if (s*(pos.current_stop-ep.plan.stop)<-EPS or
        not all(s*(v-pos.current_stop)>0 and s*(pos.current_target-v)>0 for v in (mark,px))):
        return result("existing_bracket_review")
    p=POLICIES[ep.plan.family]
    peak=ep.peak_net_usd
    current=ep.current_net_usd
    if peak<=EPS or peak<p.activation_r*ep.initial_risk_usd or current<=0:
        return result("insufficient_net_profit")
    desired=peak*p.retained_fraction
    # If giveback already exceeds threshold, protect a feasible share of current
    # positive net value rather than propose an impossible historical peak stop.
    if (peak-current)/peak>=p.giveback_fraction:
        desired=min(desired,current*.5)
    costs=ep.entry_fee_usd+ep.last_exit_cost_usd+ep.last_funding_usd
    raw=ep.fill+s*(desired+costs)/ep.units
    # Round toward profit, then require adequate distance; do not silently
    # clip into a stop that fails the stated protection objective.
    stop=(tick_ceil if s==1 else tick_floor)(raw,tick)
    locked=s*(stop-ep.fill)*ep.units-costs
    if (not finite(stop,locked) or stop<=0 or locked<=0
        or s*(stop-pos.current_stop)<tick-EPS or s*(mark-stop)<gap-EPS
        or s*(px-stop)<gap-EPS or s*(pos.current_target-stop)<tick-EPS):
        return result("no_feasible_tightening")
    return result("proposed",stop,locked)

@dataclass(frozen=True)
class StrategySummary:
    family: str
    version: str
    trades: int
    wins: int
    net_usd: float
    total_mfe_usd: float
    total_mae_usd: float
    positive_peak_trades: int
    capture_fraction: float|None
    total_giveback_usd: float
    trades_with_quotes: int

def summarize(episodes)->tuple[StrategySummary,...]:
    """Closed trades only; aggregate capture is sum(net)/sum(positive net peak)
    for trades with positive peak. No averaging of per-trade percentages.
    Duplicate trade IDs are invalid, including open/closed duplicates.
    """
    seen=set()
    groups={}
    for ep in episodes:
        if not isinstance(ep,Episode) or ep.trade_id in seen:
            raise ValueError("invalid_or_duplicate_episode")
        seen.add(ep.trade_id)
        if ep.closed:
            groups.setdefault((ep.plan.family,ep.plan.version),[]).append(metrics(ep))
    out=[]
    for (family,version),ms in sorted(groups.items()):
        pos=[m for m in ms if m.peak_net_usd is not None and m.peak_net_usd>EPS]
        denom=sum(m.peak_net_usd for m in pos)
        out.append(StrategySummary(family,version,len(ms),sum(m.net_usd>0 for m in ms),
            sum(m.net_usd for m in ms),sum(m.mfe_usd for m in ms),sum(m.mae_usd for m in ms),
            len(pos),sum(m.net_usd for m in pos)/denom if denom>EPS else None,
            sum(m.giveback_usd for m in ms),sum(m.samples>0 for m in ms)))
    return tuple(out)

