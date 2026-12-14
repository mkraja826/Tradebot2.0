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
        db.execute("INSERT INTO commands VALUES(?,?,'reserved',?)",(cid,kind,sh.dumps(body)))
        return result("prepared",command_id=cid,kind=kind,request=body["wire"])
    def report(self):
        with closing(self.connect(True)) as db:
            s=self.state(db)
            return result("observed",owner=sh.pack(s["owner"]),pending=self.pending(db) is not None,
                commands=db.execute("SELECT kind,status,count(*) FROM commands GROUP BY kind,status").fetchall(),
                closed=[sh.loads(r[0]) for r in db.execute("SELECT payload FROM closed ORDER BY rowid")],broker_verified=False)
    def recovery_memory(self):
        with closing(self.connect(True)) as db:
            self.state(db)
            reviews=tuple(r["review"] for (raw,) in db.execute("SELECT payload FROM closed ORDER BY rowid")
                          if (r:=sh.loads(raw)).get("review") is not None)
        return lr.Memory(tuple(sorted(reviews,key=lambda x:(x.closed_at,x.trade_id))))
    def entry(self,f,e,candidates,snapshot,policy,memory,*,modes,now,macro=None):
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
        for x in self.recovery_memory().reviews:
            if x.trade_id in combined and combined[x.trade_id]!=x:warnings.append(warning("conflicting_external_recovery_record"))
            combined[x.trade_id]=x
        memory=lr.Memory(tuple(sorted(combined.values(),key=lambda x:(x.closed_at,x.trade_id))))
        r=lr.recover(f,e,candidates,cap,policy,memory,modes=modes,macro=macro)
        if r.allocation is None:return result(r.status,warnings=warnings)
        p=r.allocation.plan
        if not isinstance(modes,dict) or modes.get(p.family)!="enabled":return result("mode_not_enabled")
        budget=r.allocation.adjusted_budget_usd;margin_budget=r.allocation.margin_budget_usd
        if not entry_compatible(p,snapshot,budget,margin_budget):
            return result("mark_bracket_mismatch",warnings=[warning("current_trigger_geometry")])
        key=next(a.setup for a in r.assessments if a.setup.family==p.family and a.setup.side==p.side)
        cid=sha256(canonical([VERSION,self.scope.account_id,self.scope.product_id,f.boundary,p.family,p.side]).encode()).hexdigest()[:32]
        with closing(self.connect()) as db,db:
            db.execute("BEGIN IMMEDIATE");s=self.state(db)
            if s["owner"] is not None or self.pending(db):return result("owned_or_unresolved")
            if s["last_at"] is not None and snapshot.at<s["last_at"]:return result("stale_entry_observation")
            if s["last_boundary"] is not None and f.boundary<=s["last_boundary"]:return result("boundary_already_used")
            native_setup=next(c.setup for c in candidates if c.family==p.family and c.setup.side==p.side)
            owner=dict(entry_id=cid,plan=p,setup=key,native_setup=native_setup,features=f,opened_at=None,filled=0,entry_fee=None,
                fill=None,entry_order_id=None,entry_terminal=False,owned_qty=0,stop=p.stop,target=p.target,extensions=0,contract_units=snapshot.contract_units,tick=snapshot.tick)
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
    def cancel_reserved(self,cid):
        """Explicit local cancellation, only before an attempt; no exchange cancel."""
        with closing(self.connect()) as db,db:
            db.execute("BEGIN IMMEDIATE");s=self.state(db)
            row=db.execute("SELECT kind,status FROM commands WHERE id=?",(cid,)).fetchone()
            if not row or row[1]!="reserved":return result("not_cancelable")
            db.execute("UPDATE commands SET status='cancelled_before_attempt' WHERE id=?",(cid,))
            if row[0]=="entry":s["owner"]=None;self.save(db,s)
            return result("cancelled_before_attempt")
    def observe(self,snapshot,receipt=None,close=None,*,now,reduction=None):
        """Normalize lifecycle from supplied current position and receipts.
        Actual broker authentication and complete fill normalization are external.
        """
        if not isinstance(snapshot,Snapshot) or not snapshot.valid(self.scope,now):
            return result("unconfirmed",warnings=[warning("snapshot_unavailable")])
        with closing(self.connect()) as db,db:
            db.execute("BEGIN IMMEDIATE");s=self.state(db);o=s["owner"];pending=self.pending(db)
            if s["last_at"] is not None and snapshot.at<s["last_at"]:return result("stale_observation")
            if o is None:return result("flat_observed" if snapshot.flat() else "unowned_exposure",warnings=[] if snapshot.flat() else [warning("unowned_position")])
            p=o["plan"];cid=o["entry_id"];q=abs(snapshot.signed_size)
            if not equal(snapshot.tick,o["tick"]) or not equal(snapshot.contract_units,o["contract_units"]):return result("product_spec_changed",warnings=[warning("product_spec_changed")])
            if pending and pending[2]=="reserved":return result("not_dispatched")
            if receipt is not None:
                if not isinstance(receipt,EntryReceipt) or not receipt.valid(self.scope,cid,p.contracts) or receipt.filled<o["filled"] or (o["entry_order_id"] is not None and receipt.order_id!=o["entry_order_id"]):
                    return result("receipt_unconfirmed",warnings=[warning("entry_receipt_mismatch")])
                if o["entry_terminal"] and (not receipt.terminal or receipt.filled!=o["filled"] or (receipt.filled and (not equal(receipt.fill_price,o["fill"]) or not equal(receipt.entry_fee,o["entry_fee"])))):
                    return result("receipt_unconfirmed",warnings=[warning("terminal_receipt_changed")])
                o.update(filled=receipt.filled,fill=receipt.fill_price,entry_fee=receipt.entry_fee,entry_terminal=receipt.terminal,entry_order_id=receipt.order_id)
                if receipt.filled and o["opened_at"] is None:o["opened_at"]=snapshot.at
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
                        review=lr.Review(cid,o["setup"],o["opened_at"],snapshot.at,net,gross,planned_risk,label,close.reason,0)
                        if not lr.valid_review(review):review=None
                    row=dict(entry_id=cid,family=p.family,version=p.version,status=status,net_usd=net,review=review,
                        filled=o["filled"],entry_fee=o["entry_fee"],exit_fees=close.exit_fees if verified else None,
                        funding_paid=close.funding_paid if verified else None,mfe_usd=None,mae_usd=None)
                row.update(closed_observed_at=snapshot.at,opened_observed_at=o["opened_at"])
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
                            ep=pr.close_episode(ep,pr.ExitFill(snapshot.at,close.average_exit,close.exit_fees,close.funding_paid,close.reason))
                            row["learning_evidence"]=dict(episode=ep,setup=o["native_setup"],features=o["features"])
                    except (ValueError,TypeError,ArithmeticError,AttributeError):pass
                db.execute("INSERT INTO closed VALUES(?,?)",(cid,sh.dumps(row)))
                db.execute("UPDATE commands SET status='resolved' WHERE status IN ('attempting','acknowledged','unknown')")
                s.update(owner=None,last_at=snapshot.at);self.save(db,s)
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
                    prot=pr.protection(retention_episode,pos,timestamp=retention_episode.last_at,mark=snapshot.mark,tick=snapshot.tick,minimum_gap=snapshot.tick,strategy_decision=d)
                    if prot.status=="proposed":d=Decision("update_stop","profit_retention",stop=prot.suggested_stop)
            if d.action=="maintain":return result("holding")
            stop,target=o["stop"],o["target"]
            if d.action!="close":
                if not snapshot.protected() or not equal(snapshot.stop,stop) or not equal(snapshot.target,target):
                    return result("protective_orders_unverified",warnings=[warning("protective_orders_unverified")])
                if d.action=="update_stop":
                    if not tick_valid(d.stop,snapshot.tick) or p.side*(d.stop-stop)<snapshot.tick-EPS:return result("invalid_stop_amendment")
                    stop=d.stop;value=stop
                elif d.action=="update_target":
                    if not tick_valid(d.target,snapshot.tick) or equal(d.target,target):return result("invalid_target_amendment")
                    target=d.target;value=target
                else:return result("unsupported_decision")
                if not (p.side*(snapshot.mark-stop)>0 and p.side*(target-snapshot.mark)>0):return result("crossed_trigger")
            else:value=None
            cid=sha256(canonical([VERSION,o["entry_id"],boundary]).encode()).hexdigest()[:32]
            if db.execute("SELECT 1 FROM commands WHERE id=?",(cid,)).fetchone():return result("already_recorded")
            return self.stage(db,d.action,cid,dict(family=p.family,version=p.version,wire=wire(d.action,self.scope,cid,snapshot=snapshot,value=value,quantity=q),
                stop=stop,target=target,before_qty=q,stop_id=snapshot.stop_id,target_id=snapshot.target_id,reason=d.reason,at=now,position_key=position_key(snapshot)))

