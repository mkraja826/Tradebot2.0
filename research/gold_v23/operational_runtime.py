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
from .broker_observation import Collector
from .live_market import LiveMarket
from .legacy_demo_transport import LegacyDemoTransport
from .strategy_control import Registry
from .execution_contract import warning,equal

class Runtime:
    def __init__(self,journal,collector,market,registry,config,*,transport=None,gate=None,
                 enabled=False,clock=time.time,adapter=None):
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
        self._leased=False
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
    def cycle(self,*,funding=None,macro=None,exit_fee_rate=None,funding_paid=None):
        if self.enabled and not self._leased:raise RuntimeError("existing_account_lease_required")
        warnings=[];out=dict(version="gold-v23-operational.1",status="observing",warnings=warnings,
            execution_enabled=self.enabled,execution_effect="none")
        try:
            seed,pending=op.owned_seed(self.journal)
            lev=self.market.leverage()
            obs=self.collector.collect(seed=seed,leverage=lev,funding_paid=funding,pending_reduction=pending)
            warnings.extend(obs.warnings)
            if obs.snapshot is None:return out|dict(status="broker_read_retry")
            s=obs.snapshot;now=int(self.clock())
            observed=self.journal.observe(s,obs.entry,obs.close,now=now,reduction=obs.reduction)
            out["lifecycle"]=observed["status"];warnings.extend(observed.get("warnings",[]))
            # A reserved request was durably saved but never attempted. Expire
            # stale reservations locally; ambiguous attempts are never retried.
            with closing(self.journal.connect(True)) as db:pending_row=self.journal.pending(db)
            if pending_row:
                cid,kind,status,raw=pending_row
                if status!="reserved":return out|dict(status="awaiting_exchange_observation")
                from .shadow_trading import loads
                if now-loads(raw)["at"]>30:
                    self.journal.cancel_reserved(cid)
                    return out|dict(status="expired_unattempted_reservation")
                return self._dispatch(out,cid,kind,s,now,self.settings(warnings))
            if observed["status"] not in ("flat_observed","owned_open"):
                return out|dict(status=observed["status"])
            frame=self.market.completed(count=self.config.history_bars)
            warnings.extend(frame.warnings);now=int(self.clock())
            if not frame.bars:return out|dict(status="market_read_retry")
            if not s.valid(self.journal.scope,now):return out|dict(status="quote_read_retry")
            if observed["status"]=="owned_open":
                if obs.fill_chain_complete and observed.get("protected"):op.capture_protective_ids(self.journal,s)
                m=management.sample(self.journal,s,frame.bars,self.config,now=now,adapter=self.adapter,
                    exit_fee_rate=exit_fee_rate,funding_paid=funding_paid)
                warnings.extend(m["warnings"])
                if m["update"] is None:return out|dict(status="management_observation_retry")
                prepared=self.journal.manage(s,m["update"],now=now,boundary=frame.boundary,retention_episode=m["retention"])
                # Current owner management never reads or depends on entry mode.
                settings=None
            else:
                settings=self.settings(warnings)
                if settings is None:return out|dict(status="strategy_policy_unavailable")
                if not equal(s.tick,self.config.tick) or not equal(s.contract_units,self.config.contract_units):
                    return out|dict(status="contract_spec_changed")
                f,e,candidates,policy=op.native_inputs(frame.bars,self.config,s,now=now,
                    weights=settings["weights"],warnings=warnings,adapter=self.adapter)
                out.update(policy_revision=settings["revision"],evaluated_families=list(settings["modes"]))
                if not self.enabled:
                    return out|dict(status="entry_preview",candidates=len(candidates))
                # Reuse the protected gate around the complete reservation/send.
                with self.gate.entry_window() as allowed:
                    if not allowed:return out|dict(status="protected_entry_paused")
                    prepared=self.journal.entry(f,e,candidates,s,policy,self.journal.recovery_memory(),
                        modes=settings["modes"],now=now,macro=macro)
                    if prepared["status"]=="prepared":
                        return self._dispatch(out,prepared["command_id"],"entry",s,now,settings,gate_held=True)
                    return out|dict(status=prepared["status"])
            if prepared["status"]!="prepared":return out|dict(status=prepared["status"])
            return self._dispatch(out,prepared["command_id"],prepared["kind"],s,now,settings)
        except Exception:  # Sanitized retry, including existing BrokerError/HTTP failures.
            warnings.append(warning("operational_cycle_retry_required"))
            return out|dict(status="observation_retry")
    def _dispatch(self,out,cid,kind,s,now,settings,*,gate_held=False):
        if not self.enabled:
            # Preview management must not strand a local reserved command.
            self.journal.cancel_reserved(cid)
            return out|dict(status="management_preview",command_kind=kind)
        def send():
            return self.transport.dispatch(self.journal,cid,snapshot=s,now=now,
                modes=settings["modes"] if settings else None,enabled=True)
        if kind=="entry" and not gate_held:
            with self.gate.entry_window() as allowed:
                if not allowed:return out|dict(status="protected_entry_paused")
                receipt=send()
        else:receipt=send()
        return out|dict(status=receipt["status"],execution_effect=receipt.get("execution_effect","none"))
    def run(self,stop,*,interval=15,observe=lambda event:None):
        if not 10<=interval<=60:raise ValueError("existing_runtime_interval_required")
        if not self.enabled:raise ValueError("use_cycle_for_read_only_observation")
        from recover_trading.gold_v2_runtime import owner_lock,LOCK_ROOT
        with owner_lock(LOCK_ROOT,self.journal.scope.account_id):
            self._leased=True
            try:
                while not stop.is_set():
                    at=time.monotonic();event=self.cycle()
                    try:observe(event)
                    except Exception:pass  # Reporting never controls execution.
                    stop.wait(max(0,interval-(time.monotonic()-at)))
            finally:self._leased=False
