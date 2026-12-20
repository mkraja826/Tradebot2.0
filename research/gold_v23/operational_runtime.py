"""Operational composition; opt-in only, no client creation or installation.

Reuse the existing account owner lock, entry gate, demo transport and durable
execution journal. Deployment/signature/owner approval remain external. Merely
importing or constructing this class cannot acquire a lease or submit orders.
"""
from contextlib import closing
from dataclasses import replace
import sqlite3,time
from . import operational_preview as op,operational_management as management
from .demo_execution import Journal
from .loss_recovery import Memory
from .broker_observation import Collector, verify_current_flatness, Observation
from .live_market import LiveMarket
from .legacy_demo_transport import LegacyDemoTransport
from .strategy_control import Registry
from .execution_contract import warning,equal

class Runtime:
    def __init__(self,journal,collector,market,registry,config,*,transport=None,gate=None,
                 enabled=False,clock=time.time,adapter=None,context=None,entry_calendar=None,recovery_factory=None):
        if (not isinstance(journal,Journal) or not isinstance(collector,Collector)
            or not isinstance(market,LiveMarket) or not isinstance(registry,Registry)
            or collector.scope!=journal.scope or market.scope!=journal.scope or registry.account!=journal.scope.account_id):
            raise ValueError("runtime_scope_mismatch")
        if type(enabled) is not bool:raise ValueError("explicit_execution_mode_required")
        if enabled:
            try:
                from recover_trading.gold_runtime_gate import EntryGate
            except ImportError:
                raise ValueError("existing_gate_dependency_required") from None
            if not isinstance(transport,LegacyDemoTransport) or transport.scope!=journal.scope or type(gate) is not EntryGate:
                raise ValueError("existing_transport_and_gate_required")
            if transport._broker is not collector.broker or market.broker is not collector.broker:
                raise ValueError("single_demo_client_required")
        config.validate()
        self.journal=journal;self.collector=collector;self.market=market;self.registry=registry;self.config=config
        self.transport=transport;self.gate=gate;self.enabled=enabled;self.clock=clock;self.adapter=adapter
        from .live_context import Context
        self.context=context or Context(market,clock=clock)
        if not isinstance(self.context,Context) or self.context.market is not market:raise ValueError("context_scope_mismatch")
        self._leased=False
        self.recovery_worker=None
        self.recovery_status=None
        if recovery_factory is not None:
            from .accounting_worker import RecoveryWorker
            self.recovery_worker=RecoveryWorker(journal,recovery_factory,clock=clock)
        from .lifecycle_analytics import LifecycleMetrics
        self.lifecycle_metrics=LifecycleMetrics()
        self.release_identity=None
        if entry_calendar is not None and not callable(entry_calendar):raise ValueError("existing_calendar_required")
        self.entry_calendar=entry_calendar
    def settings(self,warnings):
        try:
            rev,modes,weights=self.registry.research_inputs()
            value=dict(revision=rev,modes=modes,weights=weights)
            with closing(self.journal.connect()) as db,db:
                db.execute("BEGIN IMMEDIATE");s=self.journal.state(db);s["last_policy"]=value;self.journal.save(db,s)
            return value
        except (OSError,sqlite3.Error,ValueError):
            warnings.append(warning("strategy_policy_warning_using_last_valid"))
            with closing(self.journal.connect(True)) as db:return self.journal.state(db).get("last_policy")
    def cycle(self,**kwargs):
        started=time.monotonic()
        self._evidence_context={}
        event=self._cycle(**kwargs)
        finished=time.monotonic()
        evaluation_end=event.pop("_evaluation_end",None)
        event.setdefault("warnings",[])
        try:
            event["lifecycle_analytics"]=self.lifecycle_metrics.observe(event,started=started,finished=finished,evaluation_end=evaluation_end)
        except Exception:event["warnings"].append(warning("lifecycle_analytics_unavailable"))
        if self.recovery_status is not None:
            event["accounting_worker_status"]=self.recovery_status
            if self.recovery_status=="accounting_retry_warning":
                event["warnings"].append(warning("accounting_recovery_retry"))
        event.update(observed_at=int(self.clock()),account_lease_held=self._leased,release_identity=self.release_identity,
                     engine_version="Gold V1.0.6")
        # Closure is already durable. Defer nonessential learning projection
        # until the fresh follow-up cycle, without changing trading decisions.
        if event.get("rescan_immediately") is True:
            event["learning_projection_deferred"]=True
        else:
            self._sync_learning(event)
        # Read-only dashboard projection in this journal, not a second control path.
        observer=getattr(self,"evidence",None)
        if observer is not None:
            try:
                event["evidence_health"]=observer.offer(event,self._evidence_context)
            except Exception:
                event["warnings"].append(warning("evidence_queue_unavailable"))
        elif getattr(self,"evidence_failed",False):
            event["warnings"].append(warning("evidence_start_unavailable"))
        self._evidence_context={}
        self._publish_projection(event)
        return event

    def _sync_learning(self,event):
        try:
            from .operational_learning import sync
            projected=sync(self.journal,self.journal.path.with_name("v23-learning-operational.sqlite"))
            event["learning"]=dict(recorded=projected["recorded"])
            event["warnings"].extend(projected["warnings"])
        except Exception:event["warnings"].append(warning("learning_projection_unavailable"))
    def _publish_projection(self,event):
        try:
            from .shadow_trading import dumps
            if len(dumps(event))>32768:raise ValueError("oversize_runtime_projection")
            with closing(self.journal.connect()) as db,db:
                db.execute("BEGIN IMMEDIATE");state=self.journal.state(db)
                state["runtime_status"]=event;self.journal.save(db,state)
        except Exception:event["warnings"].append(warning("runtime_reporting_unavailable"))
    def _cycle(self,*,funding=None,macro=None,exit_fee_rate=None,funding_paid=None):
        if self.enabled and not self._leased:raise RuntimeError("existing_account_lease_required")
        warnings=[];out=dict(version="gold-v23-operational.1",status="observing",warnings=warnings,
            execution_enabled=self.enabled,execution_effect="none")
        try:
            expired=self.journal.expire_unattempted(now=int(self.clock()))
            if expired["status"]=="expired_unattempted_reservation":
                return out|dict(status=expired["status"],lifecycle=expired["status"],rescan_immediately=True)
            seed,pending=op.owned_seed(self.journal)
            # Only terminal, filled journal ownership can be released by
            # independent flatness. Ambiguous submissions remain fenced.
            with closing(self.journal.connect(True)) as db:
                owner=self.journal.state(db)["owner"]
            self._evidence_context["owner"]=owner
            if seed is not None and owner is not None and owner["entry_terminal"] and owner["filled"]>0:
                current=verify_current_flatness(self.collector.broker,self.journal.scope,clock=self.clock)
                if current.flat():
                    now=int(self.clock())
                    observed=self.journal.recognize_flat_closure(current,expected_entry_id=seed.client_id,now=now)
                    warnings.extend(observed.get("warnings",[]))
                    out["lifecycle"]=observed["status"]
                    out["account"]=dict(observed_at=current.observed_at,signed_contracts=0,
                        position_complete=True,orders_complete=True,source="independent_current_exposure")
                    if observed["status"]=="flat_attribution_unverified":
                        warnings.append(warning("historical_accounting_deferred"))
                        out["rescan_immediately"]=True
                    return out|dict(status=observed["status"])
                else:
                    obs=None
                    ctx=self.context.collect(seed)
            else:
                obs=None
                ctx=self.context.collect(seed)
            warnings.extend(ctx["warnings"])
            if funding is None:funding=ctx["funding"]
            if funding_paid is None:funding_paid=ctx["funding_paid"]
            if exit_fee_rate is None:exit_fee_rate=ctx["exit_fee_rate"]
            if macro is None:macro=ctx["macro"]
            out["macro_context"]=ctx["macro_context"]
            if obs is None:
                lev=self.market.leverage()
                obs=self.collector.collect(seed=seed,leverage=lev,funding_paid=funding,pending_reduction=pending,
                    defer_exit_history=bool(seed and owner and not owner["entry_terminal"] and owner["entry_id"]==seed.client_id))
            warnings.extend(obs.warnings)
            if obs.snapshot is None:return out|dict(status="broker_read_retry")
            s=obs.snapshot;now=int(self.clock())
            out["account"]=dict(observed_at=s.at,equity_usd=s.equity,available_margin_usd=s.available_margin,
                leverage=s.leverage,signed_contracts=s.signed_size,position_complete=s.position_complete,
                orders_complete=s.orders_complete,source=obs.source)
            out["quote"]=dict(observed_at=s.at,mark=s.mark,bid=s.bid,ask=s.ask)
            out["account"].update(unrealized_gross_usd=(s.mark-s.fill)*s.signed_size*s.contract_units if s.signed_size else 0,
                                  estimated_position_margin_usd=abs(s.signed_size)*s.mark*s.contract_units/s.leverage)
            if macro is not None:macro=replace(macro,as_of=now)
            observed=self.journal.observe(s,obs.entry,obs.close,now=now,reduction=obs.reduction)
            out["lifecycle"]=observed["status"];warnings.extend(observed.get("warnings",[]))
            # A reserved request was durably saved but never attempted. Expire
            # stale reservations locally; ambiguous attempts are never retried.
            with closing(self.journal.connect(True)) as db:
                pending_row=self.journal.pending(db)
                if observed["status"]=="owned_open" and getattr(self,"evidence",None) is not None:
                    # Use the reconciled fill, quantity and legs, including the first held cycle.
                    try:self._evidence_context["owner"]=self.journal.state(db)["owner"]
                    except Exception:self._evidence_context["owner"]=None
            if pending_row:
                cid,kind,status,raw=pending_row
                if status!="reserved":return out|dict(status="awaiting_exchange_observation")
                from .shadow_trading import loads
                if now-loads(raw)["at"]>30:
                    expired=self.journal.expire_unattempted(now=now)
                    if expired["status"]=="expired_unattempted_reservation":
                        return out|dict(status=expired["status"],lifecycle=expired["status"],rescan_immediately=True)
                    return out|dict(status="awaiting_exchange_observation")
                return self._dispatch(out,cid,kind,s,now,self.settings(warnings))
            if observed["status"] in ("closed","flat_attribution_unverified","terminal_no_fill"):
                # Closure is durable; schedule the next full observation immediately.
                # Do not reuse the closure snapshot for a new order.
                out["rescan_immediately"]=True
                return out|dict(status=observed["status"])
            if observed["status"] not in ("flat_observed","owned_open"):
                return out|dict(status=observed["status"])
            frame=self.market.completed(count=self.config.history_bars)
            warnings.extend(frame.warnings);now=int(self.clock())
            out["market"]=dict(boundary=frame.boundary,observed_at=frame.observed_at,bars=len(frame.bars),
                tape_bars=sum(b.prints is not None for b in frame.bars),source=frame.source)
            if macro is not None:macro=replace(macro,as_of=now)
            self._evidence_context["bars"]=frame.bars
            if not frame.bars:return out|dict(status="market_read_retry")
            out["market"]["closes"]=[[b.end,b.close] for b in frame.bars[-96:]]
            try:
                from .tape_continuity import estimate
                out["market"]["estimated_candle_vwap"]=estimate(frame.bars)
            except Exception:warnings.append(warning("candle_estimate_unavailable"))
            if not s.valid(self.journal.scope,now):return out|dict(status="quote_read_retry")
            if observed["status"]=="owned_open":
                if obs.fill_chain_complete and observed.get("protected"):op.capture_protective_ids(self.journal,s)
                m=management.sample(self.journal,s,frame.bars,self.config,now=now,adapter=self.adapter,
                    exit_fee_rate=exit_fee_rate,funding_paid=funding_paid)
                warnings.extend(m["warnings"])
                if m["update"] is None:return out|dict(status="management_observation_retry")
                prepared=self.journal.manage(s,m["update"],now=now,boundary=frame.boundary,retention_episode=m["retention"])
                self._evidence_context["management"]=(s,m,prepared,now)
                out["management"]=dict(status=prepared["status"],reason=prepared.get("reason"),action=prepared.get("kind"))
                # Current owner management never reads or depends on entry mode.
                settings=None
            else:
                settings=self.settings(warnings)
                if settings is None:return out|dict(status="strategy_policy_unavailable")
                if not equal(s.tick,self.config.tick) or not equal(s.contract_units,self.config.contract_units):
                    return out|dict(status="contract_spec_changed")
                evaluations=[]
                f,e,candidates,policy=op.native_inputs(frame.bars,self.config,s,now=now,
                    weights=settings["weights"],warnings=warnings,adapter=self.adapter,evaluations=evaluations)
                self._evidence_context["native"]=(f,e,candidates,policy)
                self._evidence_context["macro"]=macro
                from .market_features import classify
                out.update(policy_revision=settings["revision"],evaluated_families=list(settings["modes"]),
                    family_evaluations=[e|dict(mode=settings["modes"][e["family"]]) for e in evaluations],regime=classify(f).__dict__)
                out["_evaluation_end"]=time.monotonic()
                for row in out["family_evaluations"]:
                    if row["status"]!="evaluated":row["reason"]=row["status"]
                    elif not row["candidates"]:row["reason"]="setup_conditions_not_met"
                    elif row["mode"]!="enabled":row["reason"]=row["mode"]
                if not self.enabled:
                    return out|dict(status="entry_preview",candidates=len(candidates))
                # Preserve the existing XAUT entry calendar. Owned management
                # above never depends on entry hours, dashboard or analytics.
                pause=self.entry_calendar(now) if self.entry_calendar else None
                if pause is not None:return out|dict(status="entry_scanning_paused",pause_reason=pause)
                # Reuse the protected gate around the complete reservation/send.
                with self.gate.entry_window() as allowed:
                    if not allowed:return out|dict(status="protected_entry_paused")
                    if not verify_current_flatness(self.collector.broker,self.journal.scope,clock=self.clock).flat():
                        return out|dict(status="current_exposure_not_flat")
                    now=int(self.clock())
                    if not s.valid(self.journal.scope,now):return out|dict(status="quote_read_retry")
                    # Journal.entry already incorporates persisted verified reviews.
                    prepared=self.journal.entry(f,e,candidates,s,policy,Memory(),
                        modes=settings["modes"],now=now,macro=macro,diagnostics=out)
                    if prepared["status"]=="prepared":
                        return self._dispatch(out,prepared["command_id"],"entry",s,now,settings,gate_held=True)
                    return out|dict(status=prepared["status"])
            if prepared["status"]!="prepared":return out|dict(status=prepared["status"])
            return self._dispatch(out,prepared["command_id"],prepared["kind"],s,now,settings)
        except Exception:  # Sanitized retry, including existing BrokerError/HTTP failures.
            warnings.append(warning("operational_cycle_retry_required"))
            return out|dict(status="observation_retry")
    def _dispatch(self,out,cid,kind,s,now,settings,*,gate_held=False):
        self._evidence_context["dispatch"]=(cid,kind)
        if not self.enabled:
            # Preview management must not strand a local reserved command.
            self.journal.cancel_reserved(cid)
            return out|dict(status="management_preview",command_kind=kind)
        def send():
            started=time.monotonic()
            receipt=self.transport.dispatch(self.journal,cid,snapshot=s,now=now,
                modes=settings["modes"] if settings else None,enabled=True)
            self._evidence_context["receipt"]=receipt
            try:
                from .lifecycle_analytics import elapsed
                out["submission_timing"]=dict(dispatch_seconds=elapsed(started,time.monotonic()),kind=kind,
                    outcome=receipt["status"])
            except Exception:out["warnings"].append(warning("submission_analytics_unavailable"))
            return receipt
        if kind=="entry" and self.entry_calendar is not None:
            pause=self.entry_calendar(now)
            if pause is not None:return out|dict(status="entry_scanning_paused",pause_reason=pause)
        if kind=="entry" and not gate_held:
            with self.gate.entry_window() as allowed:
                if not allowed:return out|dict(status="protected_entry_paused")
                if not verify_current_flatness(self.collector.broker,self.journal.scope,clock=self.clock).flat():
                    return out|dict(status="current_exposure_not_flat")
                now=int(self.clock())
                if not s.valid(self.journal.scope,now):return out|dict(status="quote_read_retry")
                receipt=send()
        else:receipt=send()
        return out|dict(status=receipt["status"],execution_effect=receipt.get("execution_effect","none"))
    def run(self,stop,*,interval=15,observe=lambda event:None):
        if not 10<=interval<=60:raise ValueError("existing_runtime_interval_required")
        if not self.enabled:raise ValueError("use_cycle_for_read_only_observation")
        from recover_trading.gold_v2_runtime import owner_lock,LOCK_ROOT
        with owner_lock(LOCK_ROOT,self.journal.scope.account_id):
            self._leased=True
            import threading,asyncio
            tape_stop=threading.Event();tape_thread=None
            from .tape_continuity import external_ready
            if self.market.tape is not None and not external_ready(self.journal.scope):
                from .live_tape import observe as observe_tape
                def collect_tape():
                    try:asyncio.run(observe_tape(self.market.tape,tape_stop))
                    except Exception:pass
                tape_thread=threading.Thread(target=collect_tape,daemon=True,name="gold-v23-public-tape")
                tape_thread.start()
            recovery_stop=threading.Event();recovery_thread=None
            def recover_accounting():
                while not recovery_stop.is_set():
                    self.recovery_status=self.recovery_worker.step()
                    recovery_stop.wait(self.recovery_worker.poll_seconds)
            try:
                if self.recovery_worker is not None and not stop.is_set():
                    recovery_thread=threading.Thread(target=recover_accounting,daemon=True,name="gold-accounting-recovery")
                    recovery_thread.start()
                immediate_followup=False
                while not stop.is_set():
                    at=time.monotonic();event=self.cycle()
                    try:observe(event)
                    except Exception:pass  # Reporting never controls execution.
                    # One immediate rescan after a durable closure, rather than
                    # waiting the remainder of the ordinary polling interval.
                    if not immediate_followup and event.get("rescan_immediately") is True and event.get("lifecycle") in ("closed","flat_attribution_unverified","terminal_no_fill","expired_unattempted_reservation"):
                        immediate_followup=True
                        continue
                    immediate_followup=False
                    stop.wait(max(0,interval-(time.monotonic()-at)))
            finally:
                recovery_stop.set()
                if recovery_thread is not None:recovery_thread.join(timeout=2)
                tape_stop.set()
                if tape_thread is not None:tape_thread.join(timeout=2)
                self._leased=False
