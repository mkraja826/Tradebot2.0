"""M21 offline position read model. No order, broker, or settings authority.

An explicit trusted adapter must supply account-scoped snapshots. A missing
snapshot is not a flat account. Reported brackets are observations, not orders.
"""
from dataclasses import dataclass, asdict
from .contracts import Decision, finite
from .profit_retention import Episode, OWNERS, metrics, POLICIES
from .strategy_memory import scope

VERSION="gold-v23-position-intelligence.1"
EPS=1e-8

@dataclass(frozen=True)
class EntryEvidence:
    boundary:int
    setup_identity:str
    regime:str
    base_score:int|None=None
    adjusted_score:int|None=None
    risk_budget_usd:float|None=None
    macro_direction:float|None=None

@dataclass(frozen=True)
class Amendment:
    timestamp:int
    family:str
    version:str
    kind:str
    old_price:float
    new_price:float
    reason:str
    state:str  # proposed, observed, rejected
    reference:str|None=None

@dataclass(frozen=True)
class ExitEvidence:
    timestamp:int
    family:str
    version:str
    decision:Decision

@dataclass(frozen=True)
class OpenPosition:
    episode:Episode
    entry:EntryEvidence|None=None
    reported_contracts:int|None=None
    mark:float|None=None
    current_stop:float|None=None
    current_target:float|None=None
    amendments:tuple[Amendment,...]=()
    exit_evidence:ExitEvidence|None=None

@dataclass(frozen=True)
class Snapshot:
    account_id:str
    environment:str
    symbol:str
    observed_at:int
    positions:tuple[OpenPosition,...]
    source:str
    complete:bool=False

def _time(v):
    return type(v) is int and v>=0

def _positive(v):
    return finite(v) and v>0

def _near(a,b):
    return abs(a-b)<=max(EPS,abs(b)*1e-9)

def _score(x):
    return x is None or (type(x) is int and 0<=x<=10000)

def _entry(x,ep):
    if (not isinstance(x,EntryEvidence) or not _time(x.boundary)
        or x.boundary%300 or not 0<x.boundary<=ep.opened_at
        or not isinstance(x.setup_identity,str) or not x.setup_identity.strip()
        or x.regime not in ("trend","range","compression","expansion","mixed")
        or not _score(x.base_score) or not _score(x.adjusted_score)
        or (x.risk_budget_usd is not None and not _positive(x.risk_budget_usd))
        or (x.macro_direction is not None and
            (not finite(x.macro_direction) or not -1<=x.macro_direction<=1))):
        return None
    return asdict(x)

def _episode(ep,now):
    from .contracts import EntryPlan
    if not isinstance(ep,Episode) or not isinstance(ep.plan,EntryPlan):
        return False
    p=ep.plan
    return (ep.closed is False and isinstance(ep.trade_id,str) and bool(ep.trade_id.strip())
        and p.family in OWNERS and p.version==OWNERS[p.family]
        and type(p.side) is int and p.side in (-1,1)
        and type(p.contracts) is int and p.contracts>0
        and all(_positive(v) for v in (p.entry,p.stop,p.target,p.atr,ep.fill,
            ep.contract_units,ep.units,ep.initial_risk_usd,p.risk_usd,p.net_reward_usd))
        and finite(ep.entry_fee_usd,p.costs_per_unit) and min(ep.entry_fee_usd,p.costs_per_unit)>=0
        and p.side*(p.entry-p.stop)>0 and p.side*(p.target-p.entry)>0
        and _time(ep.opened_at) and _time(ep.last_at) and ep.opened_at<=ep.last_at<=now
        and type(ep.samples) is int and ep.samples>=0)

def describe(x,now):
    """Separate supplied position observation from model P&L and proposals."""
    if not isinstance(x,OpenPosition) or not _episode(x.episode,now):
        raise ValueError("invalid_position_evidence")
    ep=x.episode;p=ep.plan;s=p.side
    warnings=set()
    entry=_entry(x.entry,ep)
    if entry is None: warnings.add("entry_intelligence_missing_or_invalid")
    if x.reported_contracts is None: warnings.add("reported_quantity_missing")
    elif type(x.reported_contracts) is not int or x.reported_contracts!=p.contracts:
        warnings.add("quantity_mismatch")
    mark=x.mark if _positive(x.mark) else None
    stop=x.current_stop if _positive(x.current_stop) else None
    target=x.current_target if _positive(x.current_target) else None
    if mark is None: warnings.add("mark_missing_or_invalid")
    if stop is None or target is None: warnings.add("bracket_missing_or_invalid")
    if stop is not None and s*(stop-p.stop)<-EPS: warnings.add("observed_stop_loosened")
    if mark is not None and ((stop is not None and s*(mark-stop)<=0)
        or (target is not None and s*(target-mark)<=0)):
        warnings.add("mark_outside_reported_bracket")
    if now-ep.last_at>60: warnings.add("stale_quote")
    observed={"stop":p.stop,"target":p.target}
    history=[]
    previous=ep.opened_at
    refs=set()
    amendments=x.amendments if type(x.amendments) is tuple else ()
    if type(x.amendments) is not tuple: warnings.add("invalid_amendment")
    for a in amendments:
        if (not isinstance(a,Amendment) or not _time(a.timestamp)
            or not previous<=a.timestamp<=now or (a.family,a.version)!=(p.family,p.version)
            or a.kind not in ("stop","target") or a.state not in ("proposed","observed","rejected")
            or not _positive(a.old_price) or not _positive(a.new_price)
            or not isinstance(a.reason,str) or not a.reason.strip()
            or (a.state=="observed" and (not isinstance(a.reference,str) or not a.reference.strip()))
            or (a.reference is not None and not isinstance(a.reference,str))):
            warnings.add("invalid_amendment")
            continue
        previous=a.timestamp
        if a.reference and a.reference in refs:
            warnings.add("duplicate_amendment_reference")
            continue
        if a.reference: refs.add(a.reference)
        if a.state=="observed":
            if not _near(a.old_price,observed[a.kind]): warnings.add("amendment_chain_mismatch")
            if a.kind=="stop" and s*(a.new_price-a.old_price)<-EPS:
                warnings.add("observed_stop_loosened")
            observed[a.kind]=a.new_price
        history.append(asdict(a))
    if stop is not None and not _near(stop,observed["stop"]): warnings.add("stop_history_mismatch")
    if target is not None and not _near(target,observed["target"]): warnings.add("target_history_mismatch")
    pnl=None
    if ep.samples==0:
        warnings.add("no_quote_samples")
    elif (not finite(ep.mfe_usd,ep.mae_usd,ep.peak_net_usd,ep.current_net_usd,
                     ep.last_exit_price,ep.last_exit_cost_usd,ep.last_funding_usd)
          or min(ep.mfe_usd,ep.mae_usd,ep.last_exit_cost_usd)<0 or ep.last_exit_price<=0):
        warnings.add("invalid_profit_evidence")
    else:
        gross=s*(ep.last_exit_price-ep.fill)*ep.units
        net=gross-ep.entry_fee_usd-ep.last_exit_cost_usd-ep.last_funding_usd
        if (not finite(gross,net) or not _near(net,ep.current_net_usd)
            or ep.mfe_usd+EPS<max(0.,gross) or ep.mae_usd+EPS<max(0.,-gross)
            or ep.peak_net_usd+EPS<net):
            warnings.add("profit_evidence_mismatch")
        else:
            m=metrics(ep)
            pnl=dict(gross_usd=gross,net_usd=m.net_usd,net_r=m.net_r,
                entry_fee_usd=ep.entry_fee_usd,estimated_exit_cost_usd=ep.last_exit_cost_usd,
                funding_usd=ep.last_funding_usd,executable_side_price=ep.last_exit_price,
                quote_side="bid" if s==1 else "ask",observed_at=ep.last_at,samples=m.samples,
                mfe_usd=m.mfe_usd,mae_usd=m.mae_usd,peak_net_usd=m.peak_net_usd,
                giveback_usd=m.giveback_usd,capture_fraction=m.capture_fraction,
                giveback_fraction=m.giveback_fraction)
            if x.reported_contracts is not None and x.reported_contracts!=p.contracts:
                warnings.add("pnl_fixed_quantity_model_only")
    exit_info=None
    ex=x.exit_evidence
    if ex is None: warnings.add("exit_intelligence_missing")
    elif (not isinstance(ex,ExitEvidence) or not _time(ex.timestamp)
        or not ep.opened_at<=ex.timestamp<=now or (ex.family,ex.version)!=(p.family,p.version)
        or not isinstance(ex.decision,Decision) or ex.decision.action not in ("maintain","close","update_stop","update_target")
        or not isinstance(ex.decision.reason,str) or not ex.decision.reason.strip()
        or (ex.decision.action=="update_stop" and (not _positive(ex.decision.stop) or ex.decision.target is not None))
        or (ex.decision.action=="update_target" and (not _positive(ex.decision.target) or ex.decision.stop is not None))
        or (ex.decision.action in ("maintain","close") and (ex.decision.stop is not None or ex.decision.target is not None))):
        warnings.add("invalid_exit_intelligence")
    else:
        exit_info=dict(timestamp=ex.timestamp,action=ex.decision.action,reason=ex.decision.reason,
                       proposed_stop=ex.decision.stop,proposed_target=ex.decision.target,
                       state="advisory_only")
        if now-ex.timestamp>60: warnings.add("stale_exit_intelligence")
    return dict(trade_id=ep.trade_id,family=p.family,version=p.version,side="long" if s==1 else "short",
        opened_at=ep.opened_at,planned_entry=p.entry,entry_fill=ep.fill,contracts=p.contracts,
        reported_contracts=x.reported_contracts if type(x.reported_contracts) is int else None,
        contract_units=ep.contract_units,initial_risk_usd=ep.initial_risk_usd,initial_atr=p.atr,
        planned_net_reward_usd=p.net_reward_usd,initial_stop=p.stop,initial_target=p.target,
        mark=mark,current_stop=stop,current_target=target,entry=entry,pnl=pnl,
        retention_policy=asdict(POLICIES[p.family]),amendments=history,exit_intelligence=exit_info,
        warnings=[dict(code=w,severity="warning") for w in sorted(warnings)])

class Monitor:
    def __init__(self,provider,*,account_id,environment,symbol):
        self.account=scope(account_id,environment,symbol)
        if not callable(provider): raise ValueError("snapshot_provider_required")
        self.provider=provider
    def report(self,*,as_of):
        if not _time(as_of): raise ValueError("invalid_as_of")
        snap=self.provider()
        if (not isinstance(snap,Snapshot) or
            (snap.account_id,snap.environment,snap.symbol)!=(self.account,"delta_india_demo","XAUTUSD")
            or not _time(snap.observed_at) or snap.observed_at>as_of
            or not isinstance(snap.source,str) or not snap.source.strip()
            or type(snap.positions) is not tuple or type(snap.complete) is not bool):
            raise ValueError("snapshot_unavailable_or_scope_mismatch")
        warnings=[]
        if not snap.complete: warnings.append("incomplete_position_snapshot")
        if as_of-snap.observed_at>60: warnings.append("stale_position_snapshot")
        rows=[]
        seen=set()
        for x in snap.positions:
            try:
                row=describe(x,snap.observed_at)
                if row["trade_id"] in seen:
                    warnings.append("duplicate_trade_identity")
                    continue
                seen.add(row["trade_id"])
                rows.append(row)
            except (ValueError,TypeError,ArithmeticError,AttributeError):
                warnings.append("invalid_position_excluded")
        if len(rows)>1: warnings.append("multiple_reported_positions")
        status=("warnings" if warnings or any(r["warnings"] for r in rows) else
                "positions_observed" if rows else "flat_reported")
        return dict(version=VERSION,environment="delta_india_demo",symbol="XAUTUSD",
            currency="USD",as_of=as_of,observed_at=snap.observed_at,source=snap.source,
            complete=snap.complete,status=status,positions=rows,
            warnings=[dict(code=w,severity="warning") for w in sorted(set(warnings))],
            execution_effect="none",broker_verified=False,runtime_connected=False)

