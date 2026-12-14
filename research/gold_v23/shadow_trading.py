"""M27 persistent isolated candle-observation shadow simulator.

No exchange clients, credentials, order submission, runtime settings or service
management. Historical and forward inputs are caller-supplied completed bars;
fills at next reference open are simulated retrospectively when observed.
"""
from dataclasses import dataclass,fields,is_dataclass,replace,asdict
from datetime import date
from pathlib import Path
from contextlib import closing
from math import isfinite
import json,os,sqlite3
from . import historical_backtest as bt, profit_retention as pr, loss_recovery as lr
from . import structure_breakout as sb, volatility_expansion as ve, vwap_mean_reversion as vw, opening_range_breakout as orb
from .backtest_features import NativeAdapter
from .arbitration import REGISTRY,Candidate
from .contracts import EntryPlan,Position,Decision,finite,tick_ceil,tick_floor
from .strategy_memory import scope
from .market_features import Features

VERSION="gold-v23-shadow.1"
APP_ID=0x47532733
SCHEMA=1
REGIMES=("trend","range","compression","expansion","mixed")

@dataclass(frozen=True)
class Pending:
    signal:bt.Signal
    plan:EntryPlan
    signal_at:int
    risk_factor:float
    entry_features:Features|None=None
    selection:dict|None=None

@dataclass
class ShadowPosition:
    active:bt.Active
    episode:pr.Episode
    risk_factor:float
    entry_features:Features|None=None
    selection:dict|None=None
    last_decision:Decision|None=None

# Explicit whitelist, no pickle or dynamic class imports.
CLASSES=(bt.Bar,bt.Signal,bt.Active,EntryPlan,Position,pr.Episode,lr.Review,lr.SetupKey,
    Pending,ShadowPosition,Features,Decision,sb.Bar,sb.BreakoutPlan,ve.ExpansionPlan,vw.Vwap,vw.TradePrint,
    vw.ReversionPlan,orb.Bar,orb.Session,orb.OpeningRange,orb.OrbPlan,
    *(cls for _,_,cls,_ in REGISTRY))
TYPES={c.__module__+"."+c.__name__:c for c in CLASSES}
def pack(x):
    if is_dataclass(x):
        tag=type(x).__module__+"."+type(x).__name__
        if tag not in TYPES:raise ValueError("unregistered_shadow_type")
        return {"$type":tag,"fields":{f.name:pack(getattr(x,f.name)) for f in fields(x)}}
    if type(x) is date:return {"$date":x.isoformat()}
    if type(x) is tuple:return {"$tuple":[pack(v) for v in x]}
    if isinstance(x,list):return [pack(v) for v in x]
    if isinstance(x,dict):return {k:pack(v) for k,v in x.items()}
    return x

def unpack(x):
    if isinstance(x,list):return [unpack(v) for v in x]
    if not isinstance(x,dict):return x
    if "$type" in x:return TYPES[x["$type"]](**{k:unpack(v) for k,v in x["fields"].items()})
    if "$date" in x:return date.fromisoformat(x["$date"])
    if "$tuple" in x:return tuple(unpack(v) for v in x["$tuple"])
    return {k:unpack(v) for k,v in x.items()}

def dumps(x):return json.dumps(pack(x),sort_keys=True,separators=(",",":"),allow_nan=False)
def loads(x):return unpack(json.loads(x))

def initial(c):
    return dict(last_observed=None,history=(),observations=0,warning_counts={},portfolios={
        f:dict(equity=c.initial_equity,high=c.initial_equity,drawdown=0.,drawdown_fraction=0.,
            active=None,pending=None,evidence_bars=0,attempts=0,declined=0,fill_rejected=0,
            recovery_repeats=0,recovery_reductions=0,retention_updates=0)
        for f in bt.FAMILIES})

def candidate(signal,at):
    return Candidate(signal.family,at,signal.setup)

def modeled_quote(ep,b,c):
    # Synthetic executable-side prices from a reference close. Spread/slip
    # already embedded; only commission and funding deducted separately.
    bid=c.fill(b.close,-1);ask=c.fill(b.close,1)
    px=bid if ep.plan.side==1 else ask
    return pr.Quote(b.end,bid,ask,c.fee(px,ep.units),c.funding(ep.fill,ep.units,b.end-ep.opened_at))

def terminal(sp,price,ts,reason,c):
    a=sp.active;r=bt.close(a,price,ts,reason,c)
    ep=sp.episode
    label_reason="sl" if reason in ("gap_stop","ambiguous_stop_first","stop") else reason
    ep=pr.close_episode(ep,pr.ExitFill(ts,r["exit"],c.fee(r["exit"],ep.units),r["funding_usd"],label_reason))
    metrics=pr.metrics(ep)
    if abs(metrics.net_usd-r["net_usd"])>bt.EPS:raise ValueError("shadow_cost_mismatch")
    r.update(trade_id=ep.trade_id,risk_factor=sp.risk_factor,initial_risk_usd=ep.initial_risk_usd,
        close_sample_mfe_usd=metrics.mfe_usd,close_sample_mae_usd=metrics.mae_usd,
        close_sample_peak_net_usd=metrics.peak_net_usd,close_sample_giveback_usd=metrics.giveback_usd,
        close_sample_capture_fraction=metrics.capture_fraction,quote_samples=metrics.samples)
    return r,ep

def retention(sp,d,b,c):
    a=sp.active
    proposal=pr.protection(sp.episode,a.position,timestamp=b.end,mark=b.close,tick=c.tick,
        minimum_gap=c.tick,strategy_decision=d)
    if proposal.status!="proposed":return d
    # M15 proposes executable exit price. Convert back to reference trigger
    # to preserve the modeled adverse exit adjustment at simulated SL fill.
    s=a.position.plan.side
    raw=proposal.suggested_stop/(1-s*(c.half_spread_bps+c.slippage_bps)/10000)
    stop=(tick_ceil if s==1 else tick_floor)(raw,c.tick)
    if s*(b.close-stop)<c.tick-bt.EPS:return d
    return Decision("update_stop","shadow_profit_retention",stop=stop)

class Shadow:
    def __init__(self,path,*,account_id,config,source,mode,adapter_factory=NativeAdapter,coordinator=None):
        config.validate()
        self.account=scope(account_id,config.environment,config.symbol)
        if not isinstance(source,str) or not source.strip() or len(source)>128 or mode not in ("archive","forward_observation"):
            raise ValueError("invalid_shadow_source")
        self.path=Path(path).absolute()
        if not self.path.name.startswith("shadow-") or self.path.suffix!=".sqlite" or any(p.is_symlink() for p in (self.path,*self.path.parents)):
            raise ValueError("dedicated_shadow_path_required")
        self.config=config;self.source=source;self.mode=mode;self.factory=adapter_factory;self.coordinator=coordinator
        self.identity=dumps(dict(account=self.account,config=asdict(config),source=source,mode=mode,version=VERSION))
        if coordinator is not None:
            self.identity=dumps(dict(base=self.identity,lane=coordinator.lane,policy_identity=coordinator.identity))
        created=False
        try:
            fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd);created=True
        except FileExistsError:pass
        if not self.path.is_file():raise ValueError("shadow_path_not_regular")
        with closing(self._connect()) as db,db:
            db.execute("BEGIN IMMEDIATE")
            if created:
                db.execute("PRAGMA application_id="+str(APP_ID))
                db.execute("PRAGMA user_version="+str(SCHEMA))
                db.execute("CREATE TABLE snapshot(id INTEGER PRIMARY KEY CHECK(id=1),identity TEXT NOT NULL,state TEXT NOT NULL)")
                db.execute("CREATE TABLE trades(trade_id TEXT PRIMARY KEY,family TEXT NOT NULL,closed_at INTEGER NOT NULL,payload TEXT NOT NULL,review TEXT)")
                db.execute("CREATE INDEX trade_family_time ON trades(family,closed_at,trade_id)")
                db.execute("INSERT INTO snapshot VALUES(1,?,?)",(self.identity,dumps(initial(config))))
            self._check(db)

    def _connect(self,readonly=False):
        db=sqlite3.connect(self.path.as_uri()+("?mode=ro" if readonly else "?mode=rw"),uri=True,timeout=5)
        if readonly:db.execute("PRAGMA query_only=ON")
        return db

    def _check(self,db):
        if db.execute("PRAGMA application_id").fetchone()[0]!=APP_ID or db.execute("PRAGMA user_version").fetchone()[0]!=SCHEMA:
            raise ValueError("foreign_shadow_database")
        row=db.execute("SELECT identity,state FROM snapshot WHERE id=1").fetchone()
        if row is None or row[0]!=self.identity:raise ValueError("shadow_identity_mismatch")
        return loads(row[1])

    def ingest(self,b,*,observed_at,macro=None):
        # Warning-only input rejection: no invented bars, no mutation to live state.
        def result(status,warnings=(),closed=0):
            return dict(status=status,warnings=[dict(code=w,severity="warning") for w in warnings],
                closed_trades=closed,execution_effect="none")
        if not bt.valid_bar(b) or type(observed_at) is not int or observed_at<b.end:
            return result("not_processed",("invalid_or_incomplete_observation",))
        c=self.config;warnings=set();closed=0
        with closing(self._connect()) as db,db:
            db.execute("BEGIN IMMEDIATE")
            state=self._check(db);history=state["history"]
            if history:
                prior=history[-1]
                if b.start==prior.start:
                    return result("duplicate" if b==prior else "not_processed",
                                  () if b==prior else ("conflicting_observation",))
                if b.start!=prior.end or observed_at<state["last_observed"]:
                    return result("not_processed",("gap_or_out_of_order_observation",))
            if self.mode=="forward_observation" and observed_at-b.end>60:warnings.add("late_observation")
            history=(history+(b,))[-c.history_bars:]
            adapter=self.factory()
            coordinator=self.coordinator
            settings=coordinator.settings(state,warnings) if coordinator else None
            for family,st in state["portfolios"].items():
                sp=st["active"]
                if st["pending"] is not None:
                    pending=st["pending"];st["pending"]=None
                    if pending.signal_at!=b.start:raise ValueError("pending_boundary_mismatch")
                    equity=coordinator.equity(state,family) if coordinator else st["equity"]
                    cap=c.risk_fraction*pending.risk_factor
                    if pending.selection is not None and equity>0:
                        budget=pending.selection["risk_budget_usd"]
                        if coordinator and settings:
                            weight=dict(settings["weights"])[family]
                            budget*=min(1.,weight/pending.selection["family_weight"])
                        cap=min(cap,budget/equity)
                    adjusted=replace(c,risk_fraction=cap)
                    expired=hasattr(pending.plan,"window") and b.start>=pending.plan.window.entry_cutoff
                    allowed=not coordinator or coordinator.entry_allowed(settings,family)
                    a=None if expired or not allowed or equity<=0 else bt.open_position(pending.signal,pending.plan,b,pending.signal_at,equity,adjusted)
                    if a is None:st["fill_rejected"]+=1
                    else:
                        ep=pr.open_episode(f"{family}:{a.signal_at}:{a.position.plan.side}",a.position.plan,
                            fill=a.position.fill,contract_units=c.contract_units,opened_at=a.opened,
                            entry_fee_usd=a.entry_fee,environment=c.environment,symbol=c.symbol)
                        sp=ShadowPosition(a,ep,pending.risk_factor,pending.entry_features,pending.selection)
                if sp:
                    a=sp.active
                    if (a.position.plan.family,a.position.plan.version)!=(family,pr.OWNERS[family]) or a.position.plan!=sp.episode.plan:
                        raise ValueError("shadow_owner_mismatch")
                    hit=bt.bracket(a,b)
                    if hit is None or hit[2]!=b.start:bt.observe(a,b.open,b.start,c)
                    if hit:
                        price,reason,ts=hit
                        bt.observe(a,price,ts,c)
                        r,ep=terminal(sp,price,ts,reason,c)
                        review=None
                        try:
                            review=lr.review(ep,candidate(a.signal,a.signal_at),environment=c.environment,symbol=c.symbol)
                        except (ValueError,TypeError,ArithmeticError,AttributeError):
                            warnings.add("loss_review_unavailable:"+family)
                        r["loss_classification"]=review.label if review else None
                        if sp.entry_features is not None:
                            r["learning_evidence"]=dict(episode=ep,signal=a.signal,features=sp.entry_features)
                            r["selection"]=sp.selection
                        db.execute("INSERT INTO trades VALUES(?,?,?,?,?)",(r["trade_id"],family,ts,dumps(r),dumps(review) if review else None))
                        st["equity"]+=r["net_usd"];sp=None;closed+=1
                    else:
                        for price in (b.low,b.high,b.close):bt.observe(a,price,b.end,c)
                        a.bars+=1;s=a.position.plan.side
                        if s*(b.close-a.best_close)>bt.EPS:a.best_close=b.close;a.since_progress=0
                        else:a.since_progress+=1
                        a.extreme=max(a.extreme,b.high) if s==1 else min(a.extreme,b.low)
                        sp.episode=pr.observe(sp.episode,modeled_quote(sp.episode,b,c))
                        try:
                            d=adapter.manage(family,history,a,c)
                            if not isinstance(d,Decision):raise ValueError("bad_decision")
                            d=retention(sp,d,b,c)
                            sp.last_decision=d
                            n=len(a.amendments);bt.amend(a,d,b,c)
                            if len(a.amendments)>n and d.reason=="shadow_profit_retention":st["retention_updates"]+=1
                        except (ValueError,TypeError,ArithmeticError,AttributeError):
                            warnings.add("management_evidence_unavailable:"+family)
                st["active"]=sp
                mark=st["equity"]+(bt.net_at(sp.active,b.close,b.end,c) if sp else 0.)
                st["high"]=max(st["high"],mark);dd=st["high"]-mark
                st["drawdown"]=max(st["drawdown"],dd)
                st["drawdown_fraction"]=max(st["drawdown_fraction"],dd/st["high"])
                if coordinator:continue
                try:
                    available=adapter.available(family,history)
                except (ValueError,TypeError,ArithmeticError,AttributeError):
                    warnings.add("feature_evidence_unavailable:"+family);continue
                if not available:
                    warnings.add("feature_evidence_missing:"+family);continue
                st["evidence_bars"]+=1
                if sp or st["equity"]<=0:continue
                try:
                    signals=tuple(adapter.signals(family,history,c))
                    if not signals:continue
                    if len(signals)>16:raise ValueError("too_many_signals")
                    memory=lr.Memory(tuple(loads(x[0]) for x in db.execute(
                        "SELECT review FROM trades WHERE family=? AND review IS NOT NULL ORDER BY closed_at,trade_id",(family,))))
                    plans=[]
                    for signal in signals:
                        if not isinstance(signal,bt.Signal) or signal.family!=family or signal.regime not in REGIMES:
                            warnings.add("foreign_or_invalid_signal:"+family);continue
                        st["attempts"]+=1
                        try:
                            assessment=lr.assess(memory,candidate(signal,b.end),as_of=b.end)
                            if assessment.status=="failed_setup_repeat":st["recovery_repeats"]+=1;continue
                            factor=assessment.risk_factor
                            version,planner=bt.PLANNERS[family]
                            p=planner(signal.setup,tick=c.tick,contract_units=c.contract_units,
                                risk_budget_usd=st["equity"]*c.risk_fraction*factor,max_contracts=c.max_contracts,
                                costs_per_unit=c.cost_per_unit(b.close))
                            if p is None:st["declined"]+=1;continue
                            if (p.family,p.version)!=(family,version):raise ValueError("foreign_plan")
                            plans.append(Pending(signal,p,b.end,factor))
                        except (ValueError,TypeError,ArithmeticError,AttributeError):
                            warnings.add("candidate_evidence_unavailable:"+family)
                    if plans:
                        selected=max(plans,key=lambda x:(x.plan.net_reward_usd/x.plan.risk_usd,x.plan.side))
                        st["pending"]=selected
                        if selected.risk_factor<1:st["recovery_reductions"]+=1
                except (ValueError,TypeError,ArithmeticError,AttributeError):
                    warnings.add("signal_evidence_unavailable:"+family)
            if coordinator:
                coordinator.select(state,db,history,adapter,c,settings,macro,warnings)
            for w in warnings:state["warning_counts"][w]=state["warning_counts"].get(w,0)+1
            state.update(history=history,last_observed=observed_at,observations=state["observations"]+1)
            db.execute("UPDATE snapshot SET state=? WHERE id=1",(dumps(state),))
        return result("processed",tuple(sorted(warnings)),closed)

    def report(self):
        with closing(self._connect(readonly=True)) as db,db:
            db.execute("BEGIN")
            state=self._check(db);out=[]
            for f,st in state["portfolios"].items():
                records=[loads(r[0]) for r in db.execute("SELECT payload FROM trades WHERE family=? ORDER BY closed_at,trade_id",(f,))]
                for r in records:r.pop("learning_evidence",None)
                sp=st["active"];positive=[r for r in records if r["peak_net_usd"]>0]
                peak=sum(r["peak_net_usd"] for r in positive)
                labels={}
                for r in records:
                    label=r["loss_classification"] or "unavailable"
                    labels[label]=labels.get(label,0)+1
                out.append(dict(family=f,version=pr.OWNERS[f],status="simulated" if records else "open_or_pending" if sp or st["pending"] else "no_trades" if st["evidence_bars"] else "insufficient_evidence",
                    **bt.summary(records),equity_usd=st["equity"],max_drawdown_usd=st["drawdown"] if st["evidence_bars"] else None,
                    max_drawdown_fraction=st["drawdown_fraction"] if st["evidence_bars"] else None,
                    evidence_bars=st["evidence_bars"],candidate_attempts=st["attempts"],declined=st["declined"],fill_rejected=st["fill_rejected"],
                    recovery_repeats=st["recovery_repeats"],recovery_reductions=st["recovery_reductions"],retention_updates=st["retention_updates"],
                    capture_fraction=sum(r["net_usd"] for r in positive)/peak if peak>bt.EPS else None,
                    giveback_usd=sum(r["giveback_usd"] for r in records) if records else None,
                    loss_counts=labels,regime_results={k:bt.summary([r for r in records if r["regime"]==k]) for k in REGIMES},
                    open_position=None if sp is None else dict(trade_id=sp.episode.trade_id,position=pack(asdict(sp.active.position)),
                        retention=asdict(pr.metrics(sp.episode)),risk_factor=sp.risk_factor,amendments=sp.active.amendments),
                    pending_signal=None if st["pending"] is None else pack(asdict(st["pending"])),
                    trade_history=records))
            return dict(version=VERSION,environment=self.config.environment,symbol=self.config.symbol,mode=self.mode,
                source=self.source,observations=state["observations"],last_observed=state["last_observed"],
                history_bars=len(state["history"]),strategies=out,warning_counts=state["warning_counts"],
                integration=state.get("integration"),execution_effect="none",
                broker_verified=False,runtime_connected=False)

