"""M28 isolated composition: independent comparison and shared selected lane.

Only caller-provided observations. No broker/exchange/service authority.
Each lane commits atomically; cross-lane and learning projections are retryable,
not a distributed transaction. Dashboard mounts are optional, never deployed.
"""
from dataclasses import replace,asdict
from pathlib import Path
from contextlib import closing
import sqlite3,time
from . import (shadow_trading as sh,historical_backtest as bt,loss_recovery as lr,
    strategy_memory as sm,strategy_control as sc,arbitration as ar,risk_allocation as ra,
    macro_intelligence as mi,position_intelligence as pi,system_monitor as sysmon,
    strategy_analytics as sa,trade_review as tr)
from . import control_api,analytics_api,position_api,review_api,system_api
from .backtest_features import NativeAdapter
from .market_features import Features,Economics,classify

VERSION="gold-v23-integration.1"
LANES=("independent","shared")

class Coordinator:
    def __init__(self,registry,lane):
        if lane not in LANES:raise ValueError("invalid_lane")
        self.registry=registry;self.lane=lane
        self.identity=VERSION
    def settings(self,state,warnings):
        try:
            revision,modes,weights=self.registry.research_inputs()
            s=dict(revision=revision,modes=modes,weights=weights)
            state["policy"]=s
        except (OSError,sqlite3.Error,ValueError):
            warnings.add("strategy_settings_unavailable")
        return state.get("policy")
    def entry_allowed(self,settings,family):
        if not settings:return False
        mode=settings["modes"][family]
        return mode=="enabled" if self.lane=="shared" else mode!="disabled"
    def equity(self,state,family):
        if self.lane=="independent":return state["portfolios"][family]["equity"]
        p=state["portfolios"]
        initial=state.get("shared_initial_equity")
        if initial is None:
            # First observation has no prior trades.
            initial=state["shared_initial_equity"]=p[family]["equity"]
        return sum(x["equity"] for x in p.values())-(len(p)-1)*initial
    def select(self,state,db,history,adapter,c,settings,macro,warnings):
        b=history[-1];p=state["portfolios"]
        if self.lane=="shared":
            state.setdefault("shared_initial_equity",c.initial_equity)
            owners=[f for f,s in p.items() if s["active"] or s["pending"]]
            if len(owners)>1:raise ValueError("shared_owner_invariant")
        else:owners=[]
        info=dict(lane=self.lane,boundary=b.end,policy_revision=settings["revision"] if settings else None,
            owner=owners[0] if owners else None,selected=[],diagnostics=[],macro=None,
            capital_model="single_shared_portfolio" if self.lane=="shared" else "separate_family_portfolios",
            shared_equity_usd=self.equity(state,bt.FAMILIES[0]) if self.lane=="shared" else None)
        if self.lane=="shared":
            mark=info["shared_equity_usd"]+sum(bt.net_at(x["active"].active,b.close,b.end,c) for x in p.values() if x["active"])
            high=max(state.get("shared_high",c.initial_equity),mark)
            dd=high-mark
            state["shared_high"]=high
            state["shared_drawdown"]=max(state.get("shared_drawdown",0.),dd)
            state["shared_drawdown_fraction"]=max(state.get("shared_drawdown_fraction",0.),dd/high)
            info.update(shared_marked_equity_usd=mark,shared_max_drawdown_usd=state["shared_drawdown"],
                shared_max_drawdown_fraction=state["shared_drawdown_fraction"])
        state["integration"]=info
        if not settings:return
        try:
            f=adapter.features(history,c)
            if not isinstance(f,Features) or not f.valid() or f.boundary!=b.end or f.as_of!=b.end:
                warnings.add("shared_features_missing");return
            reg=classify(f)
            # Only macro evidence known by the completed observation boundary.
            try:ctx=mi.evaluate(macro,as_of=f.as_of)
            except (ValueError,TypeError,ArithmeticError,AttributeError):
                warnings.add("macro_evidence_invalid")
                macro=None;ctx=mi.evaluate(None,as_of=f.as_of)
            info["macro"]=asdict(ctx)
            for d in ctx.diagnostics:warnings.add("macro:"+d)
            candidates=[]
            for family,st in p.items():
                if not self.entry_allowed(settings,family) and settings["modes"][family]=="disabled":continue
                try:
                    if not adapter.available(family,history):
                        warnings.add("feature_evidence_missing:"+family);continue
                    st["evidence_bars"]+=1
                    if st["active"] or st["pending"]:continue
                    for signal in adapter.signals(family,history,c):
                        if signal.family!=family:raise ValueError("foreign_signal")
                        x=signal.setup
                        kwargs={"entry":f.entry(x.side)}
                        if hasattr(x,"spread"):kwargs["spread"]=f.spread
                        x=replace(x,**kwargs)
                        candidates.append(ar.Candidate(family,b.end,x));st["attempts"]+=1
                except (ValueError,TypeError,ArithmeticError,AttributeError):
                    warnings.add("candidate_evidence_unavailable:"+family)
            if not candidates:return
            reviews=tuple(sh.loads(x[0]) for x in db.execute("SELECT review FROM trades WHERE review IS NOT NULL ORDER BY closed_at,trade_id"))
            memory=lr.Memory(reviews)
            weights=settings["weights"]
            risk=ra.RiskPolicy(c.risk_fraction,c.margin_fraction,weights)
            # Planning is deliberately conservative: modeled round-trip spread,
            # slippage and 8h funding reserve. No duplicate deduction at fills.
            def economics(equity):
                return Economics(c.tick,c.contract_units,equity*c.risk_fraction,c.max_contracts,
                    b.close*2*c.commission_bps/10000,b.close*2*(c.half_spread_bps+c.slippage_bps)/10000,
                    b.close*c.funding_bps_per_8h/10000)
            groups=[(None,candidates)] if self.lane=="shared" else [(family,[x for x in candidates if x.family==family]) for family in bt.FAMILIES]
            for family,group in groups:
                if not group:continue
                if family is None and owners:continue
                if family is not None and not self.entry_allowed(settings,family):continue
                equity=self.equity(state,family or bt.FAMILIES[0])
                if equity<=0:continue
                modes=settings["modes"] if family is None else {family:"enabled"}
                cap=ra.DemoCapital(c.environment,c.symbol,equity,equity,c.leverage,True,False)
                result=lr.recover(f,economics(equity),group,cap,risk,memory,modes=modes,macro=macro)
                baseline=result.baseline.arbitration if result.baseline else None
                info["diagnostics"].append(dict(family=family,status=result.status,
                    ranked=[] if baseline is None else [dict(family=x.family,side=x.side,mode=x.mode,score=x.score,
                        base_score=x.base_score) for x in baseline.ranked],
                    rejected=list(result.rejected),
                    candidates=[] if baseline is None else [asdict(d) for d in baseline.diagnostics]))
                for a in result.assessments:
                    if a.status=="failed_setup_repeat":p[a.setup.family]["recovery_repeats"]+=1
                if result.allocation is None:continue
                alloc=result.allocation;plan=alloc.plan
                if not self.entry_allowed(settings,plan.family):raise ValueError("selection_mode_mismatch")
                matches=[x for x in group if (x.family,x.setup.side)==(plan.family,plan.side)]
                if len(matches)!=1:raise ValueError("selection_identity_mismatch")
                a=next(x for x in result.assessments if (x.setup.family,x.setup.side)==(plan.family,plan.side))
                winner=baseline.selected
                meta=dict(lane=self.lane,revision=settings["revision"],base_score=winner.base_score,
                    adjusted_score=alloc.score,macro_direction=ctx.direction,risk_budget_usd=alloc.adjusted_budget_usd,
                    family_weight=alloc.family_weight,score_factor=alloc.score_factor,volatility_factor=alloc.volatility_factor,
                    spread_factor=alloc.spread_factor,loss_factor=a.risk_factor,limiting_caps=alloc.limiting_caps)
                st=p[plan.family]
                if st["active"] or st["pending"]:raise ValueError("owner_already_exists")
                st["pending"]=sh.Pending(bt.Signal(plan.family,matches[0].setup,reg.primary),plan,b.end,a.risk_factor,f,meta)
                if a.risk_factor<1:st["recovery_reductions"]+=1
                info["selected"].append(dict(family=plan.family,side=plan.side,contracts=plan.contracts,**meta))
                if family is None:info["owner"]=plan.family
        except (ValueError,TypeError,ArithmeticError,AttributeError,KeyError,sqlite3.Error):
            warnings.add("integration_selection_evidence_unavailable")

class Integrated:
    def __init__(self,root,*,account_id,config,source,mode,initial_modes=None,adapter_factory=NativeAdapter):
        config.validate();self.account=sm.scope(account_id,config.environment,config.symbol)
        self.root=Path(root).absolute()
        if not self.root.name.startswith("v23-integration-") or any(p.is_symlink() for p in (self.root,*self.root.parents)):
            raise ValueError("dedicated_integration_root_required")
        self.root.mkdir(mode=0o700,exist_ok=True)
        self.config=config;self.source=source;self.mode=mode
        self.scope=dict(account_id=self.account,environment=config.environment,symbol=config.symbol)
        self.registry=sc.Registry(self.root/"settings.sqlite",account=self.account,environment=config.environment,symbol=config.symbol)
        if not self.registry.path.exists():
            self.registry.initialize(initial_modes=initial_modes)
        else:self.registry.snapshot()
        self.engines={};self.ledgers={}
        for lane in LANES:
            coord=Coordinator(self.registry,lane)
            self.engines[lane]=sh.Shadow(self.root/("shadow-"+lane+".sqlite"),**self.scope_for_shadow(),
                config=config,source=source,mode=mode,adapter_factory=adapter_factory,coordinator=coord)
            path=self.root/("learning-"+lane+".sqlite")
            if path.is_symlink():raise ValueError("invalid_learning_path")
            if not path.exists():
                with sm.Ledger(path,**self.scope):pass
            self.ledgers[lane]=path
        # Projection is recoverable and not an execution dependency.
        self.projection_pending={lane:True for lane in LANES}
    def scope_for_shadow(self):return dict(account_id=self.account)
    def sync_learning(self,lane):
        """Idempotent M17 projection; failed rows are warnings, never execution gates."""
        engine=self.engines[lane];count=0;warnings=[]
        try:
            if not self.ledgers[lane].is_file():raise OSError("projection_missing")
            with closing(engine._connect(readonly=True)) as db,sm.Ledger(self.ledgers[lane],**self.scope) as ledger:
                engine._check(db)
                for (raw,) in db.execute("SELECT payload FROM trades ORDER BY closed_at,trade_id"):
                    r=sh.loads(raw)
                    try:
                        e=r["learning_evidence"];ep=e["episode"]
                        status=ledger.record(ep,ar.Candidate(r["family"],r["signal_at"],e["signal"].setup),e["features"])
                        count+=status=="recorded"
                    except (ValueError,TypeError,KeyError,sqlite3.Error,ArithmeticError):
                        warnings.append(dict(code="learning_projection_discrepancy",trade_id=r["trade_id"],severity="warning"))
        except (OSError,sqlite3.Error,ValueError):
            warnings.append(dict(code="learning_projection_unavailable",severity="warning"))
        return dict(recorded=count,warnings=warnings,execution_effect="none")
    def ingest(self,b,*,observed_at,macro=None):
        # Separate commit domains. Retry the same observation after a partial
        # failure; latest-observation duplicate handling prevents double fills.
        results={};warnings=[]
        for lane,engine in self.engines.items():
            try:
                results[lane]=engine.ingest(b,observed_at=observed_at,macro=macro)
            except (OSError,sqlite3.Error,ValueError):
                results[lane]=dict(status="not_processed",warnings=[dict(code="shadow_lane_unavailable",severity="warning")],execution_effect="none")
            warnings.extend(dict(w,lane=lane) for w in results[lane]["warnings"])
            if results[lane]["status"] in ("processed","duplicate") and (
                self.projection_pending[lane] or results[lane].get("closed_trades",0) or results[lane]["status"]=="duplicate"):
                projection=self.sync_learning(lane)
                self.projection_pending[lane]=bool(projection["warnings"])
                warnings.extend(dict(w,lane=lane) for w in projection["warnings"])
        return dict(lanes=results,warnings=warnings,execution_effect="none",broker_verified=False)
    def position_snapshot(self,lane):
        engine=self.engines[lane]
        with closing(engine._connect(readonly=True)) as db:
            state=engine._check(db);rows=[];now=state["last_observed"]
            if now is None:return None
            mark=state["history"][-1].close
            for family,st in state["portfolios"].items():
                sp=st["active"]
                if sp is None:continue
                a=sp.active;p=a.position.plan;m=sp.selection or {}
                identity=lr.key(ar.Candidate(family,a.signal_at,a.signal.setup)).identity
                entry=pi.EntryEvidence(a.signal_at,str(identity),a.signal.regime,
                    m.get("base_score"),m.get("adjusted_score"),m.get("risk_budget_usd"),m.get("macro_direction"))
                amendments=tuple(pi.Amendment(t,family,p.version,k,old,new,reason,"observed",f"shadow:{sp.episode.trade_id}:{i}")
                    for i,(t,k,old,new,reason) in enumerate(a.amendments))
                ex=pi.ExitEvidence(sp.episode.last_at,family,p.version,sp.last_decision) if sp.last_decision else None
                rows.append(pi.OpenPosition(sp.episode,entry,p.contracts,mark,a.position.current_stop,
                    a.position.current_target,amendments,ex))
            return pi.Snapshot(self.account,self.config.environment,self.config.symbol,now,tuple(rows),
                "isolated_"+lane+"_shadow_simulation",True)
    def projection_warning(self,lane):
        # Read-only coverage comparison. Does not change trading or repair data.
        try:
            with closing(self.engines[lane]._connect(readonly=True)) as a:
                self.engines[lane]._check(a)
                ids={r[0] for r in a.execute("SELECT trade_id FROM trades")}
            with closing(sqlite3.connect(self.ledgers[lane].as_uri()+"?mode=ro",uri=True)) as b:
                b.execute("PRAGMA query_only=ON")
                if b.execute("PRAGMA application_id").fetchone()[0]!=sm.APP_ID:raise ValueError("foreign_ledger")
                if b.execute("SELECT account,environment,symbol FROM scope WHERE id=1").fetchone()!=(self.account,self.config.environment,self.config.symbol):
                    raise ValueError("foreign_scope")
                projected={r[0] for r in b.execute("SELECT trade_id FROM learning")}
            if ids!=projected:return dict(code="shadow_learning_coverage_mismatch",count=len(ids^projected),severity="warning")
        except (OSError,sqlite3.Error,ValueError):
            return dict(code="shadow_learning_coverage_unavailable",severity="warning")
        return None
    def mount(self,base,existing_api,*,lane="shared",allowed_hosts=(),clock=time.time):
        if lane not in LANES:raise ValueError("invalid_lane")
        ctl=control_api.ControlAPI(self.registry,existing_api)
        h=control_api.mount(base,ctl,allowed_hosts)
        owner=self
        class LaneAnalytics(sa.Analytics):
            def report(self,**kw):
                r=super().report(**kw);r["source"]="isolated_"+lane+"_shadow_close_sampled_ledger"
                issue=owner.projection_warning(lane)
                if issue:r["warnings"].append(issue);r["status"]="warnings"
                return r
        class LaneReviews(tr.Reviews):
            def report(self,**kw):
                r=super().report(**kw);r["source"]="isolated_"+lane+"_shadow_close_sampled_ledger"
                issue=owner.projection_warning(lane)
                if issue:r["warnings"].append(issue);r["status"]="warnings"
                return r
        h=analytics_api.mount(h,analytics_api.AnalyticsAPI(LaneAnalytics(self.ledgers[lane],**self.scope),existing_api,clock=clock),allowed_hosts)
        mon=pi.Monitor(lambda:self.position_snapshot(lane),**self.scope)
        h=position_api.mount(h,position_api.PositionAPI(mon,existing_api,clock=clock),allowed_hosts)
        h=review_api.mount(h,review_api.ReviewAPI(LaneReviews(self.ledgers[lane],**self.scope),existing_api,clock=clock),allowed_hosts)
        files=(sysmon.Database("strategy_settings",self.registry.path),)+tuple(sysmon.Database("shadow_"+k,v.path) for k,v in self.engines.items())+tuple(sysmon.Database("learning_"+k,v) for k,v in self.ledgers.items())
        def health():
            engine=self.engines[lane]
            with closing(engine._connect(readonly=True)) as db:
                state=engine._check(db)
                if state["last_observed"] is None:return None
                return sysmon.Health(**self.scope,observed_at=state["last_observed"],
                market_observed_at=state["history"][-1].end,scanner_observed_at=None,
                controller_status="isolated_shadow_observation")
        monitor=sysmon.Monitor(**self.scope,disk_path=self.root,databases=files,health_provider=health)
        return system_api.mount(h,system_api.SystemAPI(monitor,existing_api,clock=clock),allowed_hosts)
