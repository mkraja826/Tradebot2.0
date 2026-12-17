"""Isolated operational observation/decision binding. No dispatch entrypoint."""
from contextlib import closing,contextmanager
from dataclasses import replace
from pathlib import Path
import fcntl,os,stat,time
from hashlib import sha256
from . import shadow_trading as sh,loss_recovery as lr
from .broker_observation import Collector,Seed
from .execution_contract import Scope,Snapshot,equal,warning
from .operational_readiness import read_completed
from .historical_backtest import Bar,Config
from .backtest_features import NativeAdapter
from .arbitration import Candidate,FAMILIES
from .market_features import Economics
from .risk_allocation import DemoCapital,RiskPolicy
from .demo_execution import Journal
from .strategy_control import Registry

VERSION="gold-v23-operational-preview.1"

@contextmanager
def local_lease(root,scope):
    """Advisory process lock in one explicit isolated root, not a cutover lease."""
    root=Path(root).absolute()
    if not isinstance(scope,Scope) or not scope.valid() or not root.name.startswith("v23-ops-") or not root.is_dir() or any(p.is_symlink() for p in (root,*root.parents)):
        raise ValueError("isolated_lease_root_required")
    name=sha256((scope.account_id+":"+str(scope.product_id)).encode()).hexdigest()
    path=root/("owner-"+name+".lock")
    fd=os.open(path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode) or os.fstat(fd).st_nlink!=1:raise ValueError("invalid_lock_file")
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield
    finally:os.close(fd)

def owned_seed(journal):
    """Read exact journal reservation and previously observed leg IDs.

    No assumed identity for an unowned position. Reuse observed leg IDs
    captured by this preview or resolved amendment commands.
    """
    with closing(journal.connect(True)) as db:
        s=journal.state(db);o=s["owner"]
        if o is None:return None,None
        row=db.execute("SELECT status,payload FROM commands WHERE id=? AND kind='entry'",(o["entry_id"],)).fetchone()
        if not row or row[0] not in ("attempting","acknowledged","unknown","resolved"):return None,None
        anchor=sh.loads(row[1])["at"];p=o["plan"];legs=set(o.get("observed_protective_ids",()));clients=[];pending=None
        for cid,kind,status,raw in db.execute("SELECT id,kind,status,payload FROM commands WHERE kind!='entry'"):
            body=sh.loads(raw);key=body.get("position_key",[])
            if len(key)<7 or key[1]!=o["entry_id"]:continue
            if kind in ("update_stop","update_target") and status=="resolved":
                legs.update(v for v in key[5:7] if type(v) is int and v>0)
            if kind=="close" and status in ("attempting","acknowledged","unknown","resolved"):
                clients.append(cid)
                if status!="resolved":pending=cid
        return Seed(o["entry_id"],anchor,p.side,p.contracts,p.stop,p.target,tuple(sorted(legs)),tuple(sorted(clients))),pending

def capture_protective_ids(journal,snapshot):
    """Persist observed leg IDs only for the matched, already-confirmed owner."""
    if not snapshot.protected():return
    with closing(journal.connect()) as db,db:
        db.execute("BEGIN IMMEDIATE");state=journal.state(db);o=state["owner"]
        if not o or o["entry_id"]!=snapshot.entry_id or state["last_at"]!=snapshot.at or not o["entry_terminal"]:
            raise ValueError("protective_owner_changed")
        if snapshot.signed_size!=o["plan"].side*o["owned_qty"] or not equal(snapshot.stop,o["stop"]) or not equal(snapshot.target,o["target"]):
            raise ValueError("protective_owner_changed")
        ids=set(o.get("observed_protective_ids",()))
        ids.update((snapshot.stop_id,snapshot.target_id))
        if len(ids)>256:raise ValueError("protective_history_limit")
        o["observed_protective_ids"]=tuple(sorted(ids));journal.save(db,state)


def feed_preview(path,config,snapshot,registry,journal,*,now,macro=None,adapter=None):
    """Completed archive bars plus observed executable quote, never dispatch.

    The archive is not a verified live exchange feed. Missing tape stays
    unavailable. Configured costs are planning assumptions, not settlement.
    """
    config.validate()
    if not isinstance(snapshot,Snapshot) or not snapshot.valid(journal.scope,now):
        return dict(status="quote_unavailable",warnings=[warning("broker_snapshot_required")],execution_effect="none")
    if not equal(config.tick,snapshot.tick) or not equal(config.contract_units,snapshot.contract_units):
        return dict(status="contract_spec_mismatch",warnings=[warning("contract_spec_mismatch")],execution_effect="none")
    boundary=now//300*300
    r=read_completed(path,start=boundary-config.history_bars*300,now=now,max_bars=config.history_bars,
        environment=journal.scope.environment,symbol=journal.scope.symbol,source="explicit_operational_archive")
    warnings=list(r["warnings"])
    out=dict(status="preview_unavailable",observations=len(r["observations"]),boundary=boundary,warnings=warnings,
        market_origin_verified=False,execution_effect="none")
    if r["next_start"]!=boundary or len(r["observations"])!=config.history_bars:
        return out
    if now-boundary>30:
        warnings.append(warning("entry_boundary_not_fresh"));return out
    bars=tuple(Bar(**x["bar"]) for x in r["observations"])
    return preview_bars(bars,config,snapshot,registry,journal,now=now,macro=macro,adapter=adapter,warnings=warnings,market_origin_verified=False)


def preview_bars(bars,config,snapshot,registry,journal,*,now,macro=None,adapter=None,warnings=(),market_origin_verified=False):
    """Shared native decisions for explicitly sourced completed market bars."""
    boundary=now//300*300
    out=dict(status="preview_unavailable",observations=len(bars),boundary=boundary,warnings=list(warnings),
        market_origin_verified=market_origin_verified,execution_effect="none")
    warnings=out["warnings"]
    if not isinstance(snapshot,Snapshot) or not snapshot.valid(journal.scope,now):return out
    if not equal(config.tick,snapshot.tick) or not equal(config.contract_units,snapshot.contract_units):return out
    from .historical_backtest import valid_bar
    if (not bars or bars[-1].end!=boundary or any(not valid_bar(b) for b in bars)
        or any(a.start>=b.start for a,b in zip(bars,bars[1:]))):return out
    if not market_origin_verified and (len(bars)!=config.history_bars
        or any(b.start!=bars[0].start+i*300 for i,b in enumerate(bars))):return out
    if market_origin_verified and (len(bars)!=config.history_bars
        or any(b.start!=bars[0].start+i*300 for i,b in enumerate(bars))):
        warnings.append(warning("live_candle_history_gap"))
    adapter=adapter or NativeAdapter()
    try:
        revision,modes,weights=registry.research_inputs()
        f,e,candidates,policy=native_inputs(bars,config,snapshot,now=now,weights=weights,warnings=warnings,adapter=adapter)
        capital=DemoCapital(journal.scope.environment,journal.scope.symbol,snapshot.equity,snapshot.available_margin,
            snapshot.leverage,snapshot.flat(),snapshot.pending_entry)
        memory=journal.recovery_memory()
        x=lr.recover(f,e,candidates,capital,policy,memory,modes=modes,macro=macro)
        out.update(status=x.status,policy_revision=revision,candidates=len(candidates),
            selected=None if x.allocation is None else dict(family=x.allocation.plan.family,side=x.allocation.plan.side,
                contracts=x.allocation.plan.contracts,score=x.allocation.score,risk_usd=x.allocation.plan.risk_usd),
            planning_costs_verified=False)
    except (OSError,ValueError,TypeError,ArithmeticError,AttributeError,KeyError):
        warnings.append(warning("preview_evidence_unavailable"))
    return out


def native_inputs(bars,config,snapshot,*,now,weights,warnings,adapter=None,evaluations=None):
    adapter=adapter or NativeAdapter()
    boundary=now//300*300
    f=adapter.features(bars,config)
    if f is None:raise ValueError("native_features_unavailable")
    f=replace(f,as_of=now,bid=snapshot.bid,ask=snapshot.ask)
    if not f.valid():raise ValueError("native_features_invalid")
    candidates=[]
    for family in FAMILIES:
        # A broken strategy must not suppress independent healthy strategies.
        # Stage each family's candidates locally so a partially invalid batch
        # cannot leak into arbitration.
        family_candidates=[]
        try:
            if not adapter.available(family,bars):
                warnings.append(warning("feature_evidence_missing:"+family))
                if evaluations is not None:evaluations.append(dict(family=family,status="feature_evidence_unavailable",candidates=None))
                continue
            signals=tuple(adapter.signals(family,bars,config))
            for sig in signals:
                if sig.family!=family:raise ValueError("foreign_signal")
                x=sig.setup;kw={"entry":f.entry(x.side)}
                if hasattr(x,"spread"):kw["spread"]=f.spread
                if hasattr(x,"as_of"):kw["as_of"]=f.as_of
                family_candidates.append(Candidate(family,boundary,replace(x,**kw)))
        except Exception:
            warnings.append(warning("strategy_evaluation_unavailable:"+family))
            if evaluations is not None:evaluations.append(dict(family=family,status="evaluation_failed",candidates=None))
            continue
        candidates.extend(family_candidates)
        if evaluations is not None:evaluations.append(dict(family=family,status="evaluated",candidates=len(family_candidates)))
    e=Economics(snapshot.tick,snapshot.contract_units,snapshot.equity*config.risk_fraction,config.max_contracts,
        snapshot.mark*2*config.commission_bps/10000,
        snapshot.mark*2*config.slippage_bps/10000,snapshot.mark*config.funding_bps_per_8h/10000)
    policy=RiskPolicy(config.risk_fraction,config.margin_fraction,weights)
    return f,e,tuple(candidates),policy

class Runtime:
    """One isolated observation pass; no entry reservation, dispatch or scheduler.

    The caller supplies an already constructed read-only collector, explicit
    research settings and a dedicated journal. No V2.2 state import.
    """
    def __init__(self,root,journal,collector,registry,config,archive,*,clock=time.time,adapter=None,live_market=None):
        self.root=Path(root).absolute()
        if not isinstance(journal,Journal) or not isinstance(collector,Collector) or collector.scope!=journal.scope:
            raise ValueError("collector_journal_scope_mismatch")
        if not isinstance(registry,Registry) or registry.path.parent!=self.root or journal.path.parent!=self.root:
            raise ValueError("isolated_scope_required")
        if registry.account!=journal.scope.account_id:
            raise ValueError("registry_scope_mismatch")
        config.validate()
        self.journal=journal;self.collector=collector;self.registry=registry;self.config=config;self.archive=archive;self.clock=clock;self.adapter=adapter
        if live_market is not None:
            from .live_market import LiveMarket
            if not isinstance(live_market,LiveMarket) or live_market.scope!=journal.scope:
                raise ValueError("live_market_scope_mismatch")
        self.live_market=live_market
    def cycle(self,*,leverage,funding=None,macro=None):
        try:
            with local_lease(self.root,self.journal.scope):
                seed,pending=owned_seed(self.journal)
                obs=self.collector.collect(seed=seed,leverage=leverage,funding_paid=funding,pending_reduction=pending)
                now=int(self.clock())
                r=dict(status="observed" if obs.snapshot is not None else "unavailable",warnings=list(obs.warnings),
                    ownership_scope="isolated_local_lock_only",cutover_verified=False,execution_effect="none")
                if obs.snapshot is None:return r
                # Reuse durable bridge lifecycle. No reservation or transport.
                state=self.journal.observe(obs.snapshot,obs.entry,obs.close,now=now,reduction=obs.reduction)
                r["lifecycle"]=state["status"];r["warnings"].extend(state.get("warnings",[]))
                r["fill_chain_complete"]=obs.fill_chain_complete
                if state["status"]=="owned_open" and state.get("protected") and obs.fill_chain_complete:
                    try:capture_protective_ids(self.journal,obs.snapshot)
                    except (OSError,ValueError):r["warnings"].append(warning("protective_lineage_record_unavailable"))
                if state["status"]=="flat_observed":
                    if self.live_market is None:
                        r["preview"]=feed_preview(self.archive,self.config,obs.snapshot,self.registry,self.journal,now=now,macro=macro,adapter=self.adapter)
                    else:
                        frame=self.live_market.completed(count=self.config.history_bars)
                        r["preview"]=preview_bars(frame.bars,self.config,obs.snapshot,self.registry,self.journal,
                            now=int(self.clock()),macro=macro,adapter=self.adapter,warnings=frame.warnings,market_origin_verified=True)
                    r["warnings"].extend(r["preview"]["warnings"])
                return r
        except BlockingIOError:
            return dict(status="local_owner_busy",warnings=[warning("local_ownership_conflict")],execution_effect="none")
