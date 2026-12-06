"""Provisional BTC demo recovery from authenticated closed fills.

Funding is UNKNOWN until reconciled, never recorded as zero. Provisional
wins cannot restore risk. All code here is local accounting; no broker sends.
"""
from dataclasses import asdict
import json
from btc_v2_research.loss_settlement import money, settle_episode
from btc_v2_research.loss_recovery_intelligence import RecoveryState, apply_close
from btc_v2_research.loss_settlement_checkpoint import SettlementCheckpoint, digest

KEY="v32_provisional_checkpoint"
MAX_PENDING=1000


def closed_episodes(journal, fills, first_sequence):
    """Partition a complete flat-to-flat fill window into owned episodes.

    Confirm entry receipt, original bracket, exact broker order economics,
    and reduce-only closes. Reject interleaved adds/reversals or missing fills.
    """
    episodes=[]; active=[]; quantity=0; entry_id=None; seen=set(); prior=None
    for f in fills:
        if (f["id"] in seen or f["symbol"]!="BTCUSD" or f["product_id"]!=84 or
                f["settlement"]!="USD" or type(f["quantity"]) is not int or
                f["quantity"]<=0 or money(f["price"])<=0 or money(f["commission_usd"])<0 or
                f["side"] not in ("buy","sell")):
            raise ValueError("invalid_fill")
        if prior is not None and (f["filled_at_us"]<prior["filled_at_us"] or
                (f["filled_at_us"]==prior["filled_at_us"] and f["order_id"]!=prior["order_id"])):
            raise ValueError("ambiguous_fill_order")
        prior=f
        seen.add(f["id"])
        oid=f["order_id"]; owned=journal.owned_order(oid)
        raw=journal.db.execute("SELECT payload FROM broker_order_history WHERE id=?",(oid,)).fetchone()
        order=json.loads(raw[0]) if raw else None
        if (not owned or not order or owned.get("product_id")!=84 or
                order["product_id"]!=84 or order["symbol"]!="BTCUSD" or
                owned.get("side")!=f["side"] or order["side"]!=f["side"] or
                type(order["reduce_only"]) is not bool or
                owned.get("reduce_only") is not order["reduce_only"]):
            raise ValueError("unowned_or_mismatched_order")
        if quantity==0:
            if order["reduce_only"]:raise ValueError("close_without_entry")
            entry_id=oid;active=[];side=f["side"]
            intent=owned.get("client_order_id")
            ack=journal.acknowledged_entry(intent)
            raw=journal.db.execute("SELECT payload FROM intents WHERE id=? AND state='confirmed'",(intent,)).fetchone()
            if not ack or ack["id"]!=oid or not raw:raise ValueError("unverified_entry_receipt")
            plan=json.loads(raw[0]);fields=plan["fields"]
            if (plan["symbol"]!="BTCUSD" or plan["action"]!="entry" or fields["side"]!=side or
                    type(fields["size"]) is not int or fields["size"]<=0):
                raise ValueError("unverified_entry_plan")
            original_stop=money(fields["stop"])
            if original_stop<=0:raise ValueError("invalid_original_stop")
        if oid==entry_id:
            if order["reduce_only"] or f["side"]!=side or any(x["order_id"]!=entry_id for x in active):
                raise ValueError("unsupported_entry_sequence")
            quantity+=f["quantity"]
        else:
            if not order["reduce_only"] or f["side"]==side:raise ValueError("unsupported_position_change")
            quantity-=f["quantity"]
            if quantity<0:raise ValueError("position_flip")
        active.append(f)
        if quantity==0:
            entry=[x for x in active if x["order_id"]==entry_id]
            exit=[x for x in active if x["order_id"]!=entry_id]
            q=sum(x["quantity"] for x in entry)
            if not exit or q>fields["size"]:raise ValueError("invalid_closed_quantity")
            for order_id in {x["order_id"] for x in active}:
                row=json.loads(journal.db.execute("SELECT payload FROM broker_order_history WHERE id=?",(order_id,)).fetchone()[0])
                if (row["state"] not in ("closed","cancelled","canceled") or
                        row["quantity"]-row["unfilled"]!=sum(x["quantity"] for x in active if x["order_id"]==order_id)):
                    raise ValueError("order_fill_coverage_mismatch")
            e=sum(money(x["price"])*x["quantity"] for x in entry)
            z=sum(money(x["price"])*x["quantity"] for x in exit)
            sign=1 if side=="buy" else -1
            risk=(e-original_stop*q)*sign*money(".001")
            if risk<=0:raise ValueError("entry_stop_risk_unverified")
            fees=sum(money(x["commission_usd"]) for x in active)
            gross=(z-e)*sign*money(".001")
            episodes.append(dict(sequence=first_sequence+len(episodes),episode_id=intent,
                fill_digest=digest(active),fill_ids=[x["id"] for x in active],
                initial_risk_usd=str(risk),gross_pnl=str(gross),fees=str(fees),
                pnl_before_funding=str(gross-fees),funding_status="pending"))
    if quantity!=0:raise ValueError("incomplete_flat_to_flat_fills")
    return episodes


def apply_episode(state,record,final=None):
    """One close, one loss step. Funding credit cannot erase a provisional loss.

    Use the worse of provisional/final P&L for reductions, and require both a
    positive provisional result and verified positive final result for wins.
    """
    provisional=money(record["pnl_before_funding"])
    pnl=provisional if final is None else min(provisional,money(final["net_pnl"]))
    return apply_close(state,account_id=state.account_id,symbol="BTCUSD",
        sequence=record["sequence"],net_pnl=pnl,initial_risk_usd=record["initial_risk_usd"],
        reconciled=True,fully_closed=True,
        market_recovered=bool(final is not None and final["market_recovered"] is True))


class ProvisionalCheckpoint(SettlementCheckpoint):
    """Separate mode; do not mix strict and provisional checkpoint writers."""
    def _checkpoint(self):
        cp=self.journal.state(KEY)
        if cp is None:return None
        if (cp.get("schema")!=1 or cp["account_id"]!=self.journal.account or
                type(cp["sequence"]) is not int or type(cp["baseline_us"]) is not int or
                type(cp["through_us"]) is not int or not 0<cp["baseline_us"]<=cp["through_us"] or
                not isinstance(cp["pending"],list) or len(cp["pending"])>MAX_PENDING):
            raise ValueError("invalid_provisional_checkpoint")
        anchor=RecoveryState(**cp["final_state"])
        if (anchor.account_id!=self.journal.account or not 0<=anchor.loss_level<=3 or
                anchor.last_sequence+len(cp["pending"])!=cp["sequence"] or
                any(r["sequence"]!=anchor.last_sequence+i+1 for i,r in enumerate(cp["pending"]))):
            raise ValueError("invalid_provisional_sequence")
        return cp

    def bootstrap(self,*,snapshot,now,through_us,baseline_verified):
        if (baseline_verified is not True or not self._flat(snapshot,now) or self.journal.pending() or
                through_us!=int(snapshot["captured_at"]*1_000_000) or not self._coverage(through_us,now) or
                self.journal.state("broker_history").get("collection_started_us",through_us+1)>through_us):
            raise ValueError("unverified_provisional_baseline")
        with self.journal.db:
            if self._checkpoint() or self.recovery.recovery() or self.journal.state("v32_settlement_checkpoint"):
                raise ValueError("existing_recovery_checkpoint")
            state=RecoveryState(self.journal.account)
            self._put(self.recovery.RECOVERY_KEY,{"schema":1,"state":asdict(state)})
            self._put(KEY,dict(schema=1,account_id=self.journal.account,sequence=0,
                through_us=through_us,baseline_us=through_us,fills_sha256=digest([]),
                observed_at=now,final_state=asdict(state),pending=[]))
        return {"status":"initialized","execution_effect":"none"}

    def advance_provisional(self,*,snapshot,now):
        """Read authenticated broker fills, not a wallet-finality callback."""
        try:
            cp=self._checkpoint();state=self.recovery.recovery()
            through=int(snapshot["captured_at"]*1_000_000)
            if (cp is None or state is None or state.last_sequence!=cp["sequence"] or
                    self.journal.state("v32_settlement_checkpoint") is not None or
                    not self._flat(snapshot,now) or self.journal.pending() or
                    not cp["through_us"]<=through or not self._coverage(through,now) or
                    not self._prefix_matches(cp)):
                raise ValueError("provisional_coverage_unverified")
            watermark=self.journal.state("broker_history")
            if watermark.get("collection_started_us",cp["baseline_us"]+1)>cp["baseline_us"]:
                raise ValueError("broker_collection_gap")
            new=closed_episodes(self.journal,self._fills(cp["through_us"],through),state.last_sequence+1)
            pending=cp["pending"]+new
            if len(pending)>MAX_PENDING:raise ValueError("provisional_backlog_limit")
            for record in new:
                state,reason=apply_episode(state,record)
                if state.last_sequence!=record["sequence"]:raise ValueError("close_not_applied")
            updated=dict(cp,sequence=state.last_sequence,through_us=through,observed_at=now,
                         fills_sha256=digest(self._fills(cp["baseline_us"],through)),pending=pending)
            with self.journal.db:
                if self._checkpoint()!=cp:raise ValueError("checkpoint_changed")
                self._put(self.recovery.RECOVERY_KEY,{"schema":1,"state":asdict(state)})
                self._put(KEY,updated)
            return dict(status="advanced",sequence=state.last_sequence,enrolled=len(new),
                        pending_funding=len(pending),risk_multiplier=str(state.multiplier),
                        funding_backlog_empty=not pending,execution_effect="none")
        except (ValueError,KeyError,TypeError,ArithmeticError,AttributeError):
            return dict(status="withheld",reason="provisional_fill_evidence_incomplete",execution_effect="none")

    def finalize_prefix(self,*,finalized):
        """Consume only an ordered fully verified prefix from a commissioned source.

        Persist receipts and recompute risk once from final anchor plus remaining
        pending records. Do not restore any risk while an unresolved tail remains.
        """
        try:
            cp=self._checkpoint(); old=self.recovery.recovery()
            if (cp is None or old is None or old.last_sequence!=cp["sequence"] or
                    not self._prefix_matches(cp) or not isinstance(finalized,list) or
                    not 0<len(finalized)<=len(cp["pending"])):
                raise ValueError("invalid_final_prefix")
            anchor=RecoveryState(**cp["final_state"]); receipts=[]
            for record,item in zip(cp["pending"],finalized):
                args=item["settlement"];ep=args["episode"]
                fills=sorted(args["fills"],key=lambda f:(f["filled_at_us"],f["id"]))
                if (args["account_id"]!=self.journal.account or ep["id"]!=record["episode_id"] or
                        ep["sequence"]!=record["sequence"] or digest(fills)!=record["fill_digest"] or
                        money(ep["initial_risk_usd"])!=money(record["initial_risk_usd"])):
                    raise ValueError("final_episode_mismatch")
                result=settle_episode(**args)
                if (result.get("status")!="verified" or money(result["gross_pnl"])!=money(record["gross_pnl"]) or
                        money(result["fees"])!=money(record["fees"])):
                    raise ValueError("final_settlement_unverified")
                final=dict(net_pnl=result["net_pnl"],market_recovered=item.get("market_recovered") is True)
                anchor,reason=apply_episode(anchor,record,final)
                if anchor.last_sequence!=record["sequence"]:raise ValueError("final_close_not_applied")
                receipts.append((record["sequence"],dict(record=record,final_net_pnl=result["net_pnl"],
                    funding=result["funding"],settlement_sha256=digest(result),reason=reason)))
            pending=cp["pending"][len(finalized):]; effective=anchor
            for record in pending:effective,_=apply_episode(effective,record)
            # Do not increase exposure while pending funding could still add losses.
            if pending and effective.loss_level<old.loss_level:
                effective=RecoveryState(effective.account_id,effective.last_sequence,old.loss_level,0)
            updated=dict(cp,final_state=asdict(anchor),pending=pending)
            with self.journal.db:
                if self._checkpoint()!=cp:raise ValueError("checkpoint_changed")
                for sequence,receipt in receipts:
                    key="v32_provisional_final_receipt:"+str(sequence)
                    if self.journal.state(key) is not None:raise ValueError("duplicate_final_receipt")
                    self._put(key,receipt)
                self._put(self.recovery.RECOVERY_KEY,{"schema":1,"state":asdict(effective)})
                self._put(KEY,updated)
            return dict(status="reconciled",finalized=len(receipts),pending_funding=len(pending),
                        risk_multiplier=str(effective.multiplier),execution_effect="none")
        except (ValueError,KeyError,TypeError,ArithmeticError,AttributeError):
            return dict(status="withheld",reason="final_settlement_evidence_incomplete",execution_effect="none")
