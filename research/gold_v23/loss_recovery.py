"""M16 offline loss review and conservative recovery, demo XAUTUSD only.

No broker calls, persistent storage or order authority. Classifications describe
observed evidence, not proven root causes. All policy constants are research priors.
"""
from dataclasses import dataclass, replace
from math import floor
from .contracts import finite
from .arbitration import Candidate, REGISTRY, FAMILIES, consistent
from .market_features import Features, Economics
from .profit_retention import Episode, OWNERS
from .risk_allocation import allocate, Allocation, AllocationResult, DemoCapital, RiskPolicy

VERSION="gold-v23-loss-recovery.1"
_LOOKUP={family:cls for family,_,cls,_ in REGISTRY}
# Native setup identifiers, scoped to family, version and direction.
IDENTITY_FIELDS=("setup_id","swing_revision","revision","cycle_revision","revision","revision")
IDENTITY=dict(zip(FAMILIES,IDENTITY_FIELDS))
FAILURE_LABELS=dict(zip(FAMILIES,(
    ("trend_structure_invalidated","trend_alignment_lost_without_progress"),
    ("swing_structure_invalidated","confirmed_momentum_reversal"),
    ("failed_breakout_range_reentry",),
    ("compression_range_reentry","expansion_direction_failed","volatility_collapse_exit"),
    ("reversal_extreme_failed","adverse_trend_acceleration","equilibrium_reward_eroded"),
    ("opening_range_failure",),
)))
STALL_LABELS=("pullback_time_exit_no_followthrough","swing_time_exit_no_followthrough",
    "breakout_time_exit_no_acceptance","expansion_time_exit_no_followthrough",
    "reversion_time_exit","opening_no_followthrough")
# First-loss and repeated-loss reductions are specific to strategy, never >1.
REDUCTIONS=dict(zip(FAMILIES,((.85,.60),(.8,.55),(.8,.55),(.7,.45),(.7,.45),(.75,.50))))
EPS=1e-8

@dataclass(frozen=True)
class SetupKey:
    family: str
    version: str
    side: int
    identity: str|int

def key(c:Candidate)->SetupKey:
    if (not isinstance(c,Candidate) or not isinstance(c.family,str) or c.family not in _LOOKUP
        or not isinstance(c.setup,_LOOKUP[c.family])
        or type(c.setup.side) is not int or c.setup.side not in (-1,1)):
        raise ValueError("invalid_setup")
    ident=getattr(c.setup,IDENTITY[c.family])
    if c.family==FAMILIES[0]:
        if not isinstance(ident,str) or not ident.strip():
            raise ValueError("invalid_setup_identity")
    elif type(ident) is not int or ident<1:
        raise ValueError("invalid_setup_revision")
    return SetupKey(c.family,OWNERS[c.family],c.setup.side,ident)

@dataclass(frozen=True)
class Review:
    trade_id: str
    setup: SetupKey
    opened_at: int
    closed_at: int
    net_usd: float
    gross_usd: float
    initial_risk_usd: float
    label: str
    exit_reason: str
    quote_samples: int

@dataclass(frozen=True)
class Memory:
    # Immutable compact records, no persistence; replay caller supplies history.
    reviews: tuple[Review,...]=()

def review(ep:Episode,c:Candidate,*,environment:str,symbol:str)->Review:
    if environment!="delta_india_demo" or symbol!="XAUTUSD":
        raise ValueError("demo_gold_only")
    k=key(c)
    if (not isinstance(ep,Episode) or not ep.closed
        or (ep.plan.family,ep.plan.version,ep.plan.side)!=(k.family,k.version,k.side)
        or type(c.boundary) is not int or not 0<c.boundary<=ep.opened_at
        or not finite(c.setup.entry,c.setup.atr,ep.plan.entry,ep.plan.atr)
        or abs(c.setup.entry-ep.plan.entry)>EPS or abs(c.setup.atr-ep.plan.atr)>EPS
        or not isinstance(ep.trade_id,str) or not ep.trade_id.strip()
        or type(ep.opened_at) is not int or type(ep.last_at) is not int or ep.last_at<ep.opened_at
        or not isinstance(ep.exit_reason,str) or not ep.exit_reason.strip()
        or type(ep.samples) is not int or ep.samples<0
        or not finite(ep.realized_net_usd,ep.current_net_usd,ep.last_exit_price,ep.fill,
                      ep.units,ep.initial_risk_usd,ep.peak_net_usd,
                      ep.entry_fee_usd,ep.last_exit_cost_usd,ep.last_funding_usd)
        or min(ep.last_exit_price,ep.fill,ep.units,ep.initial_risk_usd)<=0
        or min(ep.entry_fee_usd,ep.last_exit_cost_usd)<0):
        raise ValueError("invalid_closed_episode")
    gross=ep.plan.side*(ep.last_exit_price-ep.fill)*ep.units
    net=gross-ep.entry_fee_usd-ep.last_exit_cost_usd-ep.last_funding_usd
    if (not finite(gross,net) or abs(net-ep.realized_net_usd)>EPS
        or abs(net-ep.current_net_usd)>EPS or ep.peak_net_usd<net-EPS):
        raise ValueError("inconsistent_closed_pnl")
    reason=ep.exit_reason
    if net>=0:
        label="win" if net>0 else "breakeven"
    elif gross>=0:
        label="cost_erosion"
    elif ep.samples>0 and ep.peak_net_usd>0:
        label="positive_peak_giveback"
    elif reason in FAILURE_LABELS[k.family]:
        label="strategy_invalidation"
    elif reason==STALL_LABELS[FAMILIES.index(k.family)]:
        label="no_followthrough"
    elif reason in ("sl","stop_loss","protective_stop"):
        label="protective_stop_loss"
    else:
        label="unclassified_loss"
    return Review(ep.trade_id,k,ep.opened_at,ep.last_at,net,gross,
                  ep.initial_risk_usd,label,reason,ep.samples)

def valid_review(r):
    if not isinstance(r,Review) or not isinstance(r.setup,SetupKey):
        return False
    k=r.setup
    valid_id=(isinstance(k.identity,str) and bool(k.identity.strip())) if k.family==FAMILIES[0] else (type(k.identity) is int and k.identity>=1)
    return (k.family in OWNERS and k.version==OWNERS[k.family] and type(k.side) is int
        and k.side in (-1,1) and valid_id and isinstance(r.trade_id,str) and bool(r.trade_id.strip())
        and type(r.opened_at) is int and type(r.closed_at) is int and 0<=r.opened_at<=r.closed_at
        and finite(r.net_usd,r.gross_usd,r.initial_risk_usd) and r.initial_risk_usd>0
        and type(r.quote_samples) is int and r.quote_samples>=0
        and isinstance(r.exit_reason,str) and bool(r.exit_reason.strip())
        and ((r.net_usd>0 and r.label=="win") or (r.net_usd==0 and r.label=="breakeven")
             or (r.net_usd<0 and r.label in ("cost_erosion","positive_peak_giveback",
                  "strategy_invalidation","no_followthrough","protective_stop_loss","unclassified_loss"))))

def valid_memory(m):
    if not isinstance(m,Memory) or type(m.reviews) is not tuple or not all(valid_review(r) for r in m.reviews):
        return False
    ids=[r.trade_id for r in m.reviews]
    return len(ids)==len(set(ids))

def remember(m:Memory,r:Review)->Memory:
    if not valid_memory(m) or not valid_review(r) or any(x.trade_id==r.trade_id for x in m.reviews):
        raise ValueError("invalid_or_duplicate_review")
    return Memory(tuple(sorted(m.reviews+(r,),key=lambda x:(x.closed_at,x.trade_id))))

@dataclass(frozen=True)
class Assessment:
    setup: SetupKey
    status: str
    loss_streak: int
    risk_factor: float
    last_loss_label: str|None

def assess(m:Memory,c:Candidate,*,as_of:int)->Assessment:
    k=key(c)
    if not valid_memory(m) or type(as_of) is not int or any(r.closed_at>as_of for r in m.reviews):
        raise ValueError("invalid_or_future_memory")
    history=sorted((r for r in m.reviews if (r.setup.family,r.setup.version)==(k.family,k.version)),
                   key=lambda r:(r.closed_at,r.trade_id),reverse=True)
    streak=0
    for r in history:
        if r.net_usd>=0:
            break
        streak+=1
    latest_loss=next((r for r in history if r.net_usd<0),None)
    same_side=[r for r in history if r.net_usd<0 and r.setup.side==k.side]
    # IDs must remain stable across scans. Revision ordering is per strategy
    # and side, not a timestamp or a new ID generated per scan.
    repeat=any(k.identity==r.setup.identity if isinstance(k.identity,str)
               else k.identity<=r.setup.identity for r in same_side)
    first,repeated=REDUCTIONS[k.family]
    factor=1. if streak==0 else first if streak==1 else repeated
    return Assessment(k,"failed_setup_repeat" if repeat else "fresh_setup",
                      streak,factor,latest_loss.label if latest_loss else None)

@dataclass(frozen=True)
class RecoveryResult:
    status: str
    baseline: AllocationResult|None=None
    allocation: Allocation|None=None
    assessments: tuple[Assessment,...]=()
    rejected: tuple[str,...]=()
    version: str=VERSION
    execution_effect: str="none"

def recover(f:Features,e:Economics,candidates,capital:DemoCapital,policy:RiskPolicy,
            memory:Memory,*,modes=None,macro=None)->RecoveryResult:
    """Filter repeated failed setups, then use ordinary M13/M14 sizing.
    Recovery only reduces the selected ordinary allocation, never raises risk
    to recoup prior losses; no loss-dollar input to the sizing equation.
    """
    if not isinstance(f,Features) or not f.valid():
        return RecoveryResult("invalid_features")
    if not valid_memory(memory) or any(r.closed_at>f.as_of for r in memory.reviews):
        return RecoveryResult("invalid_or_future_memory")
    candidates=tuple(candidates)
    counts={}
    for c in candidates:
        try:
            k=key(c)
        except (ValueError,TypeError,AttributeError):
            continue
        group=(k.family,k.side)
        counts[group]=counts.get(group,0)+1
    eligible=[]
    assessments=[]
    rejected=[]
    for c in candidates:
        try:
            # Ignore stale/inconsistent candidates for recovery purposes. M13
            # still owns ordinary validation of those candidates.
            k=key(c)
            if counts.get((k.family,k.side),0)>1 or not consistent(c,f):
                eligible.append(c)
                continue
            a=assess(memory,c,as_of=f.as_of)
        except (ValueError,TypeError,AttributeError,ArithmeticError):
            eligible.append(c)
            continue
        assessments.append(a)
        if a.status=="failed_setup_repeat":
            rejected.append(a.setup.family+":"+str(a.setup.side))
        else:
            eligible.append(c)
    assessments=tuple(sorted(assessments,key=lambda a:(a.setup.family,a.setup.side,str(a.setup.identity))))
    rejected=tuple(sorted(rejected))
    baseline=allocate(f,e,eligible,capital,policy,modes=modes,macro=macro)
    if baseline.allocation is None:
        return RecoveryResult(baseline.status,baseline,None,assessments,rejected)
    x=baseline.allocation
    p=x.plan
    matching=[a for a in assessments if a.setup.family==p.family and a.setup.version==p.version
              and a.setup.side==p.side and a.status=="fresh_setup"]
    if len(matching)!=1:
        return RecoveryResult("missing_recovery_identity",baseline,None,assessments,rejected)
    a=matching[0]
    # Conservative scaling of both contract count and adjusted dollar budget.
    # No rounding up to one contract and no replacement strategy on failure.
    q=floor(p.contracts*a.risk_factor)
    if q<1:
        return RecoveryResult("reduced_budget_below_one_contract",baseline,None,assessments,rejected)
    ratio=q/p.contracts
    resized=replace(p,contracts=q,risk_usd=p.risk_usd*ratio,net_reward_usd=p.net_reward_usd*ratio)
    allocation=replace(x,plan=resized,adjusted_budget_usd=x.adjusted_budget_usd*a.risk_factor,
        estimated_margin_usd=x.estimated_margin_usd*ratio,estimated_cost_usd=x.estimated_cost_usd*ratio,
        notional_usd=x.notional_usd*ratio,
        limiting_caps=x.limiting_caps if a.risk_factor==1 else ("loss_recovery_reduction",))
    return RecoveryResult("allocated",baseline,allocation,assessments,rejected)


