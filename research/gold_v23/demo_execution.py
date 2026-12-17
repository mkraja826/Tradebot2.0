"""V2.3 owned execution bridge; injected transport, no live registration."""
from dataclasses import replace
from pathlib import Path
from contextlib import closing
from hashlib import sha256
import sqlite3,os
from . import shadow_trading as sh,loss_recovery as lr,profit_retention as pr
from .arbitration import REGISTRY
from .risk_allocation import DemoCapital
from .contracts import Position,Decision
from . import trend_pullback as tp,swing_continuation as sw,structure_breakout as sb
from . import volatility_expansion as ve,vwap_mean_reversion as vw,opening_range_breakout as orb
from .execution_contract import (VERSION,APP_ID,EPS,Scope,Snapshot,EntryReceipt,
    CloseEvidence,ReductionReceipt,ident,integer,equal,warning,result,canonical,
    tick_valid,position_key,entry_compatible,wire)
OWNERS={f:v for f,v,_,_ in REGISTRY}
MANAGERS=dict(zip(OWNERS,(tp.manage,sw.manage,sb.manage,ve.manage,vw.manage,orb.manage)))

class Journal:
    def __init__(self,path,scope):
        if not isinstance(scope,Scope) or not scope.valid():raise ValueError("demo_scope_required")
        self.scope=scope;self.path=Path(path).absolute()
        if not self.path.name.startswith("v23-execution-") or self.path.suffix!=".sqlite" or any(p.is_symlink() for p in (self.path,*self.path.parents)):
            raise ValueError("dedicated_execution_journal_required")
        created=False
        try:fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd);created=True
        except FileExistsError:pass
        with closing(self.connect()) as db,db:
            db.execute("BEGIN IMMEDIATE")
            if created:
                db.execute("PRAGMA application_id="+str(APP_ID))
                db.execute("CREATE TABLE state(id INTEGER PRIMARY KEY CHECK(id=1),scope TEXT NOT NULL,payload TEXT NOT NULL)")
                db.execute("CREATE TABLE commands(id TEXT PRIMARY KEY,kind TEXT NOT NULL,status TEXT NOT NULL,payload TEXT NOT NULL)")
                db.execute("CREATE TABLE closed(entry_id TEXT PRIMARY KEY,payload TEXT NOT NULL)")
                db.execute("INSERT INTO state VALUES(1,?,?)",(canonical(scope.__dict__),sh.dumps(dict(owner=None,last_at=None,last_boundary=None))))
            self.state(db)
    def connect(self,readonly=False):
        db=sqlite3.connect(self.path.as_uri()+("?mode=ro" if readonly else "?mode=rw"),uri=True,timeout=5)
        if readonly:db.execute("PRAGMA query_only=ON")
        return db
    def state(self,db):
        if db.execute("PRAGMA application_id").fetchone()[0]!=APP_ID:raise ValueError("foreign_execution_db")
        a,b=db.execute("SELECT scope,payload FROM state WHERE id=1").fetchone()
        if a!=canonical(self.scope.__dict__):raise ValueError("execution_scope_mismatch")
        return sh.loads(b)
    def save(self,db,state):db.execute("UPDATE state SET payload=? WHERE id=1",(sh.dumps(state),))
    def pending(self,db):
        row=db.execute("SELECT id,kind,status,payload FROM commands WHERE status IN ('reserved','attempting','acknowledged','unknown')").fetchall()
        if len(row)>1:raise ValueError("multiple_pending_commands")
        return row[0] if row else None
    def stage(self,db,kind,cid,body):
        if kind=="entry" and db.execute("UPDATE commands SET status='reserved',payload=? WHERE id=? AND kind='entry' AND status='cancelled_before_attempt'",(sh.dumps(body),cid)).rowcount:
            return result("prepared",command_id=cid,kind=kind,request=body["wire"])
        db.execute("INSERT INTO commands VALUES(?,?,'reserved',?)",(cid,kind,sh.dumps(body)))
        return result("prepared",command_id=cid,kind=kind,request=body["wire"])
    def report(self):
        with closing(self.connect(True)) as db:
            s=self.state(db)
            return result("observed",owner=sh.pack(s["owner"]),pending=self.pending(db) is not None,
                commands=db.execute("SELECT kind,status,count(*) FROM commands GROUP BY kind,status").fetchall(),
                closed=[sh.loads(r[0]) for r in db.execute("SELECT payload FROM closed ORDER BY rowid")],broker_verified=False)
    def accounting_pending(self,*,now,limit=1):
        if type(now) is not int or type(limit) is not int or not 1<=limit<=20:
            raise ValueError("invalid_accounting_query")
        with closing(self.connect(True)) as db:
            self.state(db)
            rows=[]
            for cid,raw in db.execute("SELECT entry_id,payload FROM closed ORDER BY rowid"):
                try:
                    row=sh.loads(raw);b=row.get("accounting_backlog")
                    if b and row["entry_id"]==cid and b["status"]=="pending" and b["next_retry_at"]<=now:
                        rows.append((cid,b))
                        if len(rows)>=limit:break
                except (ValueError,KeyError,TypeError,AttributeError,OverflowError,RecursionError):
                    continue
            return tuple(rows)
    def accounting_retry(self,cid,*,now):
        with closing(self.connect()) as db,db:
            db.execute("BEGIN IMMEDIATE");self.state(db)
            raw=db.execute("SELECT payload FROM closed WHERE entry_id=?",(cid,)).fetchone()
            if raw is None:return False
            row=sh.loads(raw[0]);b=row.get("accounting_backlog")
            if not b or b["status"]!="pending" or now<b["next_retry_at"]:return False
            b["attempts"]+=1
            b["next_retry_at"]=now+min(3600,30*2**min(b["attempts"],7))
            db.execute("UPDATE closed SET payload=? WHERE entry_id=?",(sh.dumps(row),cid))
            return True
    def accounting_enrich(self,cid,recovered,*,funding=None,now):
        """Revalidate against durable evidence and update only the closed row."""
        from .historical_recovery import enrich_accounting
        if not ident(cid) or type(now) is not int:raise ValueError("invalid_accounting_query")
        with closing(self.connect()) as db,db:
            db.execute("BEGIN IMMEDIATE");self.state(db)
            raw=db.execute("SELECT payload FROM closed WHERE entry_id=?",(cid,)).fetchone()
            if raw is None:return result("accounting_missing")
            row=sh.loads(raw[0]);b=row.get("accounting_backlog")
            if not b or b["status"] not in ("pending","resolved"):
                return result("accounting_missing")
            # Revalidate even on repeated delivery, not merely the client ID.
            projected=enrich_accounting(self.scope,cid,dict(b,status="pending"),
                                        recovered,funding=funding,now=now)
            # Scope is bound by state(db); check ownership across existing rows
            # in the same write transaction. No execution state is altered.
            for other_id,other_raw in db.execute("SELECT entry_id,payload FROM closed WHERE entry_id!=?",(cid,)):
                other=sh.loads(other_raw)
                other_b=other.get("accounting_backlog") or {}
                other_e=other.get("accounting_enrichment") or {}
                reserved={other_b.get("entry_order_id"),*other_b.get("protective_ids",()),*other_e.get("order_ids",())}
                if set(projected["order_ids"]) & reserved or set(projected["fill_ids"]) & set(other_e.get("fill_ids",())):
                    return result("accounting_cross_trade_conflict")
            previous=row.get("accounting_enrichment")
            stable=("entry_id","entry_order_id","filled","entry_price","exit_price",
                    "entry_fee","exit_fees","exchange_entry_at","exchange_exit_at","gross_usd","fill_ids","order_ids")
            if row.get("exchange_entry_at") is not None and row["exchange_entry_at"]!=projected["exchange_entry_at"]:
                return result("accounting_conflict")
            if previous is not None:
                if any(previous[k]!=projected[k] for k in stable):
                    return result("accounting_conflict")
                if previous["net_usd"] is not None:
                    if projected["net_usd"] is not None and (previous["net_usd"]!=projected["net_usd"]
                        or previous["funding_paid"]!=projected["funding_paid"]):
                        return result("accounting_conflict")
                    return result("accounting_already_recorded")
                if projected["net_usd"] is None:
                    return result("accounting_already_recorded")
            if b["status"]=="resolved" or row["status"]!="flat_attribution_unverified":
                return result("accounting_conflict")
            row["accounting_enrichment"]=projected
            row["exit_reason"]=projected["exit_reason"]
            for k in ("entry_price","exit_price","entry_fee","exit_fees","exchange_entry_at",
                      "exchange_exit_at","gross_usd","funding_paid","net_usd","accounting_status"):
                row[k]=projected[k]
            if projected["net_usd"] is not None:
                b["status"]="resolved";b["resolved_at"]=now
                # The closure status remains immutable. Only verified outcomes can
                # contribute, and only after their accounting availability time.
                origin=row.get("learning_origin")
                if origin and not b.get("reduction_clients"):
                    try:
                        from .arbitration import Candidate
                        p=origin["plan"];q=projected["filled"];ep=origin["episode"]
                        if ep is None:
                            resized=replace(p,contracts=q,risk_usd=p.risk_usd*q/p.contracts,
                                            net_reward_usd=p.net_reward_usd*q/p.contracts)
                            ep=pr.open_episode(cid,resized,fill=projected["entry_price"],contract_units=b["contract_units"],
                                opened_at=row["opened_observed_at"],entry_fee_usd=projected["entry_fee"],
                                environment=self.scope.environment,symbol=self.scope.symbol)
                        if ep.plan.contracts!=q or ep.trade_id!=cid:raise ValueError("episode_mismatch")
                        reason=projected.get("exit_reason") or "unclassified"
                        ep=pr.close_episode(ep,pr.ExitFill(now,projected["exit_price"],projected["exit_fees"],
                                                          projected["funding_paid"],reason))
                        c=Candidate(p.family,origin["features"].boundary,origin["setup"])
                        review=lr.review(ep,c,environment=self.scope.environment,symbol=self.scope.symbol)
                        if not equal(review.net_usd,projected["net_usd"]):raise ValueError("review_pnl_discrepancy")
                        row.update(review=review,learning_evidence=dict(episode=ep,setup=c.setup,features=origin["features"]))
                        row.pop("learning_origin")
                    except (ValueError,TypeError,KeyError,ArithmeticError,AttributeError):
                        row["learning_warning"]="recovered_episode_unavailable"
            db.execute("UPDATE closed SET payload=? WHERE entry_id=?",(sh.dumps(row),cid))
            return result("accounting_resolved" if b["status"]=="resolved" else "accounting_funding_pending")
    def recovery_memory(self,warnings=None):
        reviews=[]
        with closing(self.connect(True)) as db:
            self.state(db)
            for cid,raw in db.execute("SELECT entry_id,payload FROM closed ORDER BY rowid"):
                try:
                    row=sh.loads(raw);review=row.get("review")
                    if review is None:continue
                    if (not lr.valid_review(review) or review.trade_id!=cid or row["entry_id"]!=cid
                        or review.setup.family!=row["family"] or not equal(review.net_usd,row["net_usd"])
                        or (row["status"]!="closed" and (row.get("accounting_backlog") or {}).get("status")!="resolved")):
                        raise ValueError("invalid_closed_review")
                    reviews.append(review)
                except (ValueError,KeyError,TypeError,AttributeError,OverflowError,RecursionError):
                    if warnings is not None and warning("invalid_closed_review") not in warnings:
                        warnings.append(warning("invalid_closed_review"))
        return lr.Memory(tuple(sorted(reviews,key=lambda x:(x.closed_at,x.trade_id))))
    def signal_ids(self,boundary,key):
        # Only the originating strategy's revision can change a signal.
        # Never use a scan timestamp, quote, risk size or rank as a revision.
        base=[VERSION,self.scope.account_id,self.scope.product_id,boundary,key.family,key.side]
        return tuple(sha256(canonical(item).encode()).hexdigest()[:32]
                     for item in (base+[key.identity],base))

    def consumed(self,db,ids):
        return db.execute("SELECT 1 FROM commands WHERE id IN (?,?) AND status!='cancelled_before_attempt'",ids).fetchone() is not None

    def entry(self,f,e,candidates,snapshot,policy,memory,*,modes,now,macro=None,diagnostics=None):
        """Arbitrate and allocate from fresh supplied capital, not shadow equity."""
        if not isinstance(snapshot,Snapshot) or not snapshot.valid(self.scope,now) or not snapshot.flat():
            return result("entry_evidence_unconfirmed",warnings=[warning("current_flatness_unverified")])
        if not f.valid() or not 0<=now-f.as_of<=30 or not equal(e.tick,snapshot.tick) or not equal(e.contract_units,snapshot.contract_units) or not equal(f.bid,snapshot.bid) or not equal(f.ask,snapshot.ask):
            return result("entry_features_unconfirmed",warnings=[warning("feature_or_product_mismatch")])
        candidates=tuple(candidates)
        cap=DemoCapital(self.scope.environment,self.scope.symbol,snapshot.equity,snapshot.available_margin,snapshot.leverage,True,False)
        if not isinstance(modes,dict):return result("entry_policy_invalid")
        warnings=[]
        if not lr.valid_memory(memory):
            warnings.append(warning("external_recovery_memory_invalid"));memory=lr.Memory()
        combined={}
        for x in memory.reviews:
            if x.closed_at<=f.as_of:combined[x.trade_id]=x
            else:warnings.append(warning("future_recovery_record_ignored"))
        for x in self.recovery_memory(warnings).reviews:
            if x.closed_at>f.as_of:
                warnings.append(warning("future_recovery_record_ignored"));continue
            if x.trade_id in combined and combined[x.trade_id]!=x:warnings.append(warning("conflicting_external_recovery_record"))
            combined[x.trade_id]=x
        memory=lr.Memory(tuple(sorted(combined.values(),key=lambda x:(x.closed_at,x.trade_id))))
        # Remove spent signals before ranking so a runner-up can still win.
        fresh=[];spent=[]
        with closing(self.connect(True)) as db:
            for candidate in candidates:
                try:k=lr.key(candidate)
                except (TypeError,ValueError,AttributeError):
                    fresh.append(candidate);continue
                if candidate.boundary==f.boundary and self.consumed(db,self.signal_ids(f.boundary,k)):
                    spent.append((k.family,k.side))
                else:fresh.append(candidate)
        if spent and diagnostics is not None:diagnostics["consumed_signals"]=spent
        if spent and not fresh:return result("duplicate_signal")
        candidates=tuple(fresh)
        r=lr.recover(f,e,candidates,cap,policy,memory,modes=modes,macro=macro)
        if diagnostics is not None:
            try:
                from .arbitration import explain
                explain(diagnostics,r,candidates)
            except Exception:diagnostics.setdefault("warnings",[]).append(warning("arbitration_detail_unavailable"))
        if r.allocation is None:return result(r.status,warnings=warnings)
        p=r.allocation.plan
        if not isinstance(modes,dict) or modes.get(p.family)!="enabled":return result("mode_not_enabled")
        budget=r.allocation.adjusted_budget_usd;margin_budget=r.allocation.margin_budget_usd
        if not entry_compatible(p,snapshot,budget,margin_budget):
            return result("mark_bracket_mismatch",warnings=[warning("current_trigger_geometry")])
        key=next(a.setup for a in r.assessments if a.setup.family==p.family and a.setup.side==p.side)
        ids=self.signal_ids(f.boundary,key);cid=ids[0]
        with closing(self.connect()) as db,db:
            db.execute("BEGIN IMMEDIATE");s=self.state(db)
            if s["owner"] is not None or self.pending(db):return result("owned_or_unresolved")
            if s["last_at"] is not None and snapshot.at<s["last_at"]:return result("stale_entry_observation")
            if (s["last_boundary"] is not None and f.boundary<s["last_boundary"]) or now//300*300!=f.boundary:
                return result("stale_signal")
            if self.consumed(db,ids):return result("duplicate_signal")
            native_setup=next(c.setup for c in candidates if c.family==p.family and c.setup.side==p.side)
            owner=dict(entry_id=cid,plan=p,setup=key,native_setup=native_setup,features=f,opened_at=None,filled=0,entry_fee=None,
                fill=None,entry_order_id=None,entry_terminal=False,owned_qty=0,stop=p.stop,target=p.target,extensions=0,contract_units=snapshot.contract_units,tick=snapshot.tick)
            owner.update(leverage=snapshot.leverage,estimated_margin_usd=r.allocation.estimated_margin_usd)
            s.update(owner=owner,last_boundary=f.boundary,last_at=snapshot.at)
            self.save(db,s)
            return self.stage(db,"entry",cid,dict(family=p.family,version=p.version,wire=wire("entry",self.scope,cid,plan=p),at=now,position_key=position_key(snapshot),budget=budget,margin_budget=margin_budget,leverage=snapshot.leverage,equity=snapshot.equity,available_margin=snapshot.available_margin))|dict(warnings=warnings)
    def dispatch(self,cid,send,*,enabled=False,snapshot=None,now=None,modes=None):
        """Explicit injected transport; no registered live transport.
        Recheck scoped current evidence before recording an attempt. Ambiguous
        sends are never repeated automatically. No network call during staging.
        """
        if enabled is not True:return result("execution_disabled")
        if not isinstance(snapshot,Snapshot) or not snapshot.valid(self.scope,now):return result("dispatch_evidence_unconfirmed")
        with closing(self.connect()) as db,db:
            db.execute("BEGIN IMMEDIATE");s=self.state(db);o=s["owner"]
            row=db.execute("SELECT status,kind,payload FROM commands WHERE id=?",(cid,)).fetchone()
            if row is None or row[0]!="reserved" or o is None:return result("already_recorded_or_missing")
            body=sh.loads(row[2]);p=o["plan"]
            if (not 0<=now-body["at"]<=30 or snapshot.at<s["last_at"]
                or position_key(snapshot)!=body["position_key"] or not equal(snapshot.tick,o["tick"])
                or not equal(snapshot.contract_units,o["contract_units"])):
                return result("dispatch_evidence_changed",warnings=[warning("fresh_identity_required")])
            if row[1]=="entry":
                if o.get("features") is not None and now//300*300!=o["features"].boundary:
                    return result("stale_signal")
                if (not isinstance(modes,dict) or modes.get(p.family)!="enabled" or
                    not equal(snapshot.leverage,body["leverage"]) or
                    not entry_compatible(p,snapshot,body["budget"]*min(1.,snapshot.equity/body["equity"]),body["margin_budget"]*min(1.,snapshot.available_margin/body["available_margin"]) if body["available_margin"]>0 else 0.)):
                    return result("entry_dispatch_incompatible")
            elif row[1]!="close":
                if not snapshot.protected() or not p.side*(snapshot.mark-body["stop"])>0 or not p.side*(body["target"]-snapshot.mark)>0:
                    return result("management_dispatch_incompatible")
            db.execute("UPDATE commands SET status='attempting' WHERE id=?",(cid,))
        status="unknown"
        try:
            ack=send(body["wire"])
            if isinstance(ack,dict) and (ident(ack.get("id")) or integer(ack.get("id")) and ack["id"]>0):
                status="acknowledged"
        except Exception:pass
        with closing(self.connect()) as db,db:
            db.execute("UPDATE commands SET status=? WHERE id=? AND status='attempting'",(status,cid))
        return dict(status=status,transport_attempted=True,command_id=cid,execution_effect="injected_transport_only")
    def expire_unattempted(self, *, now):
        """Expire only a locally reserved command, atomically, without broker reads."""
        if not integer(now):raise ValueError("invalid_reservation_clock")
        with closing(self.connect()) as db,db:
            db.execute("BEGIN IMMEDIATE");s=self.state(db);row=self.pending(db)
            if row is None or row[2]!="reserved":return result("no_expired_reservation")
            cid,kind,_,raw=row;body=sh.loads(raw)
            crossed=kind=="entry" and integer(body["at"]) and now//300>body["at"]//300
            if not integer(body["at"]) or (now-body["at"]<=30 and not crossed):return result("no_expired_reservation")
            o=s["owner"]
            if o is None or (kind=="entry" and o["entry_id"]!=cid):
                return result("reservation_owner_mismatch")
            db.execute("UPDATE commands SET status='cancelled_before_attempt' WHERE id=? AND status='reserved'",(cid,))
            if kind=="entry":s["owner"]=None;self.save(db,s)
            return result("expired_unattempted_reservation",command_id=cid)
    def cancel_reserved(self,cid):
        """Explicit local cancellation, only before an attempt; no exchange cancel."""
        with closing(self.connect()) as db,db:
            db.execute("BEGIN IMMEDIATE");s=self.state(db)
            row=db.execute("SELECT kind,status FROM commands WHERE id=?",(cid,)).fetchone()
            if not row or row[1]!="reserved":return result("not_cancelable")
            db.execute("UPDATE commands SET status='cancelled_before_attempt' WHERE id=?",(cid,))
            if row[0]=="entry":s["owner"]=None;self.save(db,s)
            return result("cancelled_before_attempt")
    def recognize_flat_closure(self, exposure, *, expected_entry_id, now):
        """Consume independently verified current exposure, not historical accounting."""
        from .broker_observation import CurrentExposure
        if (not isinstance(exposure,CurrentExposure) or exposure.scope!=self.scope
            or not exposure.flat() or not 0<=now-int(exposure.observed_at)<=30):
            return result("unconfirmed")
        return self.observe(exposure,now=now,expected_entry_id=expected_entry_id)

    def observe(self,snapshot,receipt=None,close=None,*,now,reduction=None,expected_entry_id=None):
        """Normalize lifecycle from supplied current position and receipts.
        Actual broker authentication and complete fill normalization are external.
        """
        from .broker_observation import CurrentExposure
        exposure_only=isinstance(snapshot,CurrentExposure)
        if exposure_only:
            if (snapshot.scope!=self.scope or not snapshot.flat() or not ident(expected_entry_id)
                or not 0<=now-int(snapshot.observed_at)<=30 or receipt is not None or close is not None or reduction is not None):
                return result("unconfirmed")
            observed_at=int(snapshot.observed_at)
        elif not isinstance(snapshot,Snapshot) or not snapshot.valid(self.scope,now):
            return result("unconfirmed",warnings=[warning("snapshot_unavailable")])
        else:observed_at=snapshot.at
        precise_at=snapshot.observed_at if snapshot.observed_at is not None else observed_at
        with closing(self.connect()) as db,db:
            db.execute("BEGIN IMMEDIATE");s=self.state(db);o=s["owner"];pending=self.pending(db)
            if s["last_at"] is not None and observed_at<s["last_at"]:return result("stale_observation")
            if exposure_only and (o is None or o["entry_id"]!=expected_entry_id or not o["entry_terminal"] or not o["filled"]):
                return result("entry_outcome_unconfirmed")
            if o is None:return result("flat_observed" if snapshot.flat() else "unowned_exposure",warnings=[] if snapshot.flat() else [warning("unowned_position")])
            p=o["plan"];cid=o["entry_id"];q=abs(snapshot.signed_size)
            if not exposure_only and (not equal(snapshot.tick,o["tick"]) or not equal(snapshot.contract_units,o["contract_units"])):return result("product_spec_changed",warnings=[warning("product_spec_changed")])
            if pending and pending[2]=="reserved":return result("not_dispatched")
            if receipt is not None:
                if not isinstance(receipt,EntryReceipt) or not receipt.valid(self.scope,cid,p.contracts) or receipt.filled<o["filled"] or (o["entry_order_id"] is not None and receipt.order_id!=o["entry_order_id"]):
                    return result("receipt_unconfirmed",warnings=[warning("entry_receipt_mismatch")])
                if o["entry_terminal"] and (not receipt.terminal or receipt.filled!=o["filled"] or (receipt.filled and (not equal(receipt.fill_price,o["fill"]) or not equal(receipt.entry_fee,o["entry_fee"])))):
                    return result("receipt_unconfirmed",warnings=[warning("terminal_receipt_changed")])
                o.update(filled=receipt.filled,fill=receipt.fill_price,entry_fee=receipt.entry_fee,entry_terminal=receipt.terminal,entry_order_id=receipt.order_id)
                if receipt.filled and o["opened_at"] is None:o["opened_at"]=snapshot.at
                if receipt.first_fill_at is not None:
                    if receipt.first_fill_at>snapshot.at+1 or (o.get("exchange_entry_at") is not None and o["exchange_entry_at"]!=receipt.first_fill_at):
                        return result("receipt_unconfirmed",warnings=[warning("entry_timestamp_mismatch")])
                    o["exchange_entry_at"]=receipt.first_fill_at
            if not o["entry_terminal"]:
                s["last_at"]=snapshot.at;self.save(db,s);return result("entry_outcome_unconfirmed",warnings=[warning("entry_terminal_evidence_required")])
            if snapshot.flat():
                if not o["filled"]:
                    status="terminal_no_fill";row=dict(entry_id=cid,family=p.family,version=p.version,status=status,net_usd=None)
                else:
                    verified=isinstance(close,CloseEvidence) and close.valid(self.scope,cid,o["filled"])
                    status="closed" if verified else "flat_attribution_unverified"
                    net=(p.side*(close.average_exit-o["fill"])*o["filled"]*o["contract_units"]-o["entry_fee"]-close.exit_fees-close.funding_paid) if verified else None
                    review=None
                    if verified:
                        gross=p.side*(close.average_exit-o["fill"])*o["filled"]*o["contract_units"]
                        planned_risk=p.risk_usd*o["filled"]/p.contracts
                        label="win" if net>0 else "breakeven" if net==0 else "cost_erosion" if gross>=0 else "protective_stop_loss" if close.reason in ("sl","stop_loss","protective_stop") else "unclassified_loss"
                        review=lr.Review(cid,o["setup"],o["opened_at"],observed_at,net,gross,planned_risk,label,close.reason,0)
                        if not lr.valid_review(review):review=None
                    row=dict(entry_id=cid,family=p.family,version=p.version,status=status,net_usd=net,review=review,
                        filled=o["filled"],entry_fee=o["entry_fee"],exit_fees=close.exit_fees if verified else None,
                        funding_paid=close.funding_paid if verified else None,mfe_usd=None,mae_usd=None)
                row.update(closed_observed_at=precise_at,opened_observed_at=o["opened_at"],
                           exchange_entry_at=o.get("exchange_entry_at"),
                           exchange_exit_at=(close.last_fill_at if row["status"]=="closed"
                               and close.last_fill_at is not None
                               and close.last_fill_at<=observed_at+1
                               and (o.get("exchange_entry_at") is None or close.last_fill_at>=o["exchange_entry_at"])
                               else None))
                if o["filled"]:
                    row.update(entry_price=o["fill"],exit_price=close.average_exit if verified else None,
                               initial_stop=p.stop,initial_target=p.target,final_stop=o["stop"],final_target=o["target"],
                               side=p.side,leverage=o.get("leverage"),estimated_margin_usd=o.get("estimated_margin_usd"),
                               gross_usd=gross if verified else None,exit_reason=close.reason if verified else None)
                if row["status"]=="closed" and o.get("native_setup") is not None:
                    try:
                        ep=o.get("retention_episode")
                        # M17 supports fixed-quantity episodes. Never mislabel
                        # partial-reduction excursions as a full-size trajectory.
                        partial_commands=[sh.loads(raw) for (raw,) in db.execute("SELECT payload FROM commands WHERE kind='close'")]
                        if any(len(b.get("position_key",[]))>1 and b["position_key"][1]==cid for b in partial_commands):
                            ep=None
                        elif ep is None:
                            full=replace(p,contracts=o["filled"],risk_usd=p.risk_usd*o["filled"]/p.contracts,
                                net_reward_usd=p.net_reward_usd*o["filled"]/p.contracts)
                            ep=pr.open_episode(cid,full,fill=o["fill"],contract_units=o["contract_units"],
                                opened_at=o["opened_at"],entry_fee_usd=o["entry_fee"],environment=self.scope.environment,symbol=self.scope.symbol)
                        if ep is not None and ep.plan.contracts==o["filled"]:
                            ep=pr.close_episode(ep,pr.ExitFill(observed_at,close.average_exit,close.exit_fees,close.funding_paid,close.reason))
                            row["learning_evidence"]=dict(episode=ep,setup=o["native_setup"],features=o["features"])
                    except (ValueError,TypeError,ArithmeticError,AttributeError):pass
                if status=="flat_attribution_unverified":
                    # Atomic with closure and owner release. Keep original evidence
                    # in the existing closed record; no schema mutation at preflight.
                    entry_command=db.execute("SELECT payload FROM commands WHERE id=? AND kind='entry'",(cid,)).fetchone()
                    if not entry_command:raise ValueError("accounting_entry_command_missing")
                    body=sh.loads(entry_command[0])
                    legs=set(o.get("observed_protective_ids",()))
                    reductions=[]
                    for command_id,kind,command_status,raw in db.execute("SELECT id,kind,status,payload FROM commands WHERE kind!='entry'"):
                        b=sh.loads(raw);key=b.get("position_key",[])
                        if len(key)<7 or key[1]!=cid:continue
                        if kind in ("update_stop","update_target") and command_status=="resolved":
                            legs.update(v for v in key[5:7] if type(v) is int and v>0)
                        if kind=="close" and command_status in ("attempting","acknowledged","unknown","resolved"):
                            reductions.append(command_id)
                    if not reductions and o.get("native_setup") is not None:
                        # Only rebuild fixed-quantity episodes with original entry evidence.
                        row["learning_origin"]=dict(plan=p,features=o["features"],setup=o["native_setup"],
                                                    episode=o.get("retention_episode"))
                    row["accounting_backlog"]=dict(status="pending",anchor=body["at"],
                        upper_bound=precise_at,side=p.side,contracts=p.contracts,
                        stop=p.stop,target=p.target,protective_ids=tuple(sorted(legs)),
                        reduction_clients=tuple(sorted(reductions)),filled=o["filled"],
                        entry_order_id=o["entry_order_id"],entry_price=o["fill"],
                        entry_fee=o["entry_fee"],contract_units=o["contract_units"],
                        attempts=0,next_retry_at=observed_at)
                db.execute("INSERT INTO closed VALUES(?,?)",(cid,sh.dumps(row)))
                db.execute("UPDATE commands SET status='resolved' WHERE status IN ('attempting','acknowledged','unknown')")
                s.update(owner=None,last_at=observed_at);self.save(db,s)
                return result(status,warnings=[warning("close_attribution_missing")] if status=="flat_attribution_unverified" else [])
            if not q or snapshot.entry_id!=cid or snapshot.signed_size*p.side<=0 or q>o["filled"] or not equal(snapshot.fill,o["fill"]):
                return result("ownership_unconfirmed",warnings=[warning("position_identity_discrepancy")])
            if snapshot.pending_entry:return result("entry_outcome_unconfirmed")
            if pending:
                ident_,kind,_,raw=pending;body=sh.loads(raw)
                if kind!="entry" and kind!="close" and q!=o["owned_qty"]:return result("quantity_unconfirmed",warnings=[warning("unattributed_quantity_change")])
                if kind=="entry":
                    if q!=o["filled"]:return result("entry_quantity_unconfirmed",warnings=[warning("entry_fill_position_discrepancy")])
                    o["owned_qty"]=q
                    db.execute("UPDATE commands SET status='resolved' WHERE id=?",(ident_,))
                elif kind in ("update_stop","update_target"):
                    if not snapshot.protected() or q!=body["before_qty"] or snapshot.stop_id!=body["stop_id"] or snapshot.target_id!=body["target_id"] or not equal(snapshot.stop,body["stop"]) or not equal(snapshot.target,body["target"]):
                        return result("amendment_outcome_unconfirmed",warnings=[warning("amendment_not_observed")])
                    if kind=="update_target" and p.side*(body["target"]-o["target"])>0:o["extensions"]+=1
                    o.update(stop=body["stop"],target=body["target"])
                    db.execute("UPDATE commands SET status='resolved' WHERE id=?",(ident_,))
                elif kind=="close":
                    if not isinstance(reduction,ReductionReceipt) or not reduction.valid(self.scope,ident_,body["before_qty"],q):
                        return result("close_outcome_unconfirmed",warnings=[warning("reduce_only_outcome_pending")])
                    o["owned_qty"]=q
                    db.execute("UPDATE commands SET status='resolved' WHERE id=?",(ident_,))
            if q!=o["owned_qty"]:return result("quantity_unconfirmed",warnings=[warning("unattributed_quantity_change")])
            s["last_at"]=snapshot.at;self.save(db,s)
            protected=snapshot.protected() and equal(snapshot.stop,o["stop"]) and equal(snapshot.target,o["target"])
            return result("owned_open",contracts=q,protected=protected,warnings=[] if protected else [warning("protective_orders_unverified")])
    def manage(self,snapshot,update,*,now,boundary,retention_episode=None):
        if not isinstance(snapshot,Snapshot) or not snapshot.valid(self.scope,now):return result("snapshot_unconfirmed")
        if not integer(boundary) or boundary%300 or not 0<=now-boundary<300:return result("management_boundary_unconfirmed")
        with closing(self.connect()) as db,db:
            db.execute("BEGIN IMMEDIATE");s=self.state(db);o=s["owner"]
            if not o or self.pending(db):return result("owner_or_command_unconfirmed")
            p=o["plan"];q=abs(snapshot.signed_size)
            if not o["entry_terminal"] or not q or snapshot.entry_id!=o["entry_id"] or snapshot.signed_size*p.side<=0 or q!=o["owned_qty"] or not equal(snapshot.fill,o["fill"]) or snapshot.pending_entry or snapshot.at<s["last_at"] or not equal(snapshot.tick,o["tick"]) or not equal(snapshot.contract_units,o["contract_units"]):
                return result("ownership_unconfirmed")
            pos=Position(replace(p,contracts=q,risk_usd=p.risk_usd*q/p.contracts,net_reward_usd=p.net_reward_usd*q/p.contracts),o["fill"],o["stop"],o["target"],o["extensions"])
            if not equal(getattr(update,"mark",None),snapshot.mark):return result("market_identity_unconfirmed")
            try:d=MANAGERS[p.family](pos,update,tick=snapshot.tick)
            except (ValueError,TypeError,ArithmeticError,AttributeError):return result("management_evidence_unavailable",warnings=[warning("native_update_invalid")])
            if not isinstance(d,Decision):return result("management_evidence_unavailable")
            if d.action=="maintain" and retention_episode is not None:
                if isinstance(retention_episode,pr.Episode) and retention_episode.trade_id==o["entry_id"] and retention_episode.plan==pos.plan and equal(retention_episode.fill,pos.fill) and 0<=now-retention_episode.last_at<=30:
                    prot=pr.protection(retention_episode,pos,timestamp=retention_episode.last_at,mark=snapshot.mark,tick=snapshot.tick,minimum_gap=max(snapshot.tick,snapshot.ask-snapshot.bid),strategy_decision=d)
                    if prot.status=="proposed":d=Decision("update_stop","profit_retention",stop=prot.suggested_stop)
            if d.action=="maintain":return result("holding",reason=d.reason)
            stop,target=o["stop"],o["target"]
            if d.action!="close":
                if not snapshot.protected() or not equal(snapshot.stop,stop) or not equal(snapshot.target,target):
                    return result("protective_orders_unverified",warnings=[warning("protective_orders_unverified")])
                if d.action=="update_stop":
                    if not tick_valid(d.stop,snapshot.tick) or p.side*(d.stop-stop)<snapshot.tick-EPS:return result("invalid_stop_amendment")
                    stop=d.stop;value=stop
                elif d.action=="update_target":
                    if not tick_valid(d.target,snapshot.tick) or equal(d.target,target):return result("invalid_target_amendment")
                    cost=getattr(update,"costs_per_unit",None)
                    cost=p.costs_per_unit if cost is None else cost
                    if p.side*(d.target-pos.fill)<=cost:return result("target_below_estimated_cost")
                    target=d.target;value=target
                else:return result("unsupported_decision")
                if not (p.side*(snapshot.mark-stop)>0 and p.side*(target-snapshot.mark)>0):return result("crossed_trigger")
            else:value=None
            cid=sha256(canonical([VERSION,o["entry_id"],boundary]).encode()).hexdigest()[:32]
            if db.execute("SELECT 1 FROM commands WHERE id=?",(cid,)).fetchone():return result("already_recorded")
            return self.stage(db,d.action,cid,dict(family=p.family,version=p.version,wire=wire(d.action,self.scope,cid,snapshot=snapshot,value=value,quantity=q),
                stop=stop,target=target,before_qty=q,stop_id=snapshot.stop_id,target_id=snapshot.target_id,reason=d.reason,at=now,position_key=position_key(snapshot)))

