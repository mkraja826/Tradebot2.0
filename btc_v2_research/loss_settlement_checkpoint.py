"""Account-bound settlement checkpoints for the single BTC worker.

A checkpoint is not proof of broker finality by itself. A commissioned source
must supply complete, final settlement evidence and an authenticated flat
boundary. Atomically commit the verified recovery state and closure receipts.
No broker I/O, no order execution, no default service activation.
"""
from dataclasses import asdict
import hashlib
import json
from btc_v2_research.loss_intelligence_journal import LossIntelligenceJournal
from btc_v2_research.loss_recovery_intelligence import RecoveryState, apply_close
from btc_v2_research.loss_settlement import settle_episode

KEY = "v32_settlement_checkpoint"


def encoded(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False)


def digest(value):
    return hashlib.sha256(encoded(value).encode()).hexdigest()


class SettlementCheckpoint:
    def __init__(self,journal):
        self.journal=journal
        self.recovery=LossIntelligenceJournal(journal)

    def _flat(self,snapshot,now):
        return (snapshot["binding"].btc_id==self.journal.account and
                not snapshot["positions"] and not snapshot["orders"] and
                0<=now-snapshot["captured_at"]<=30 and
                0<=now-snapshot["quote_at"]<=10 and
                all(snapshot["identity"].get(k) is True for k in (
                    "account_identity_verified","parent_membership_verified","gold_main_isolation_verified")))

    def _coverage(self,through_us,now):
        watermark=self.journal.state("broker_history")
        return bool(watermark and watermark.get("complete") is True and
                    watermark.get("account_verified") is True and
                    type(watermark.get("through_us")) is int and
                    through_us<=watermark["through_us"]<=int(now*1_000_000) and
                    int(now*1_000_000)-watermark["through_us"]<=90_000_000)

    def _checkpoint(self):
        cp=self.journal.state(KEY)
        if cp is None:return None
        if (cp.get("schema")!=1 or cp.get("account_id")!=self.journal.account or
                type(cp.get("sequence")) is not int or cp["sequence"]<0 or
                type(cp.get("through_us")) is not int or cp["through_us"]<=0 or
                type(cp.get("baseline_us")) is not int or not 0<cp["baseline_us"]<=cp["through_us"] or
                not isinstance(cp.get("fills_sha256"),str)):
            raise ValueError("invalid_settlement_checkpoint")
        return cp

    def _put(self,key,value):
        self.journal.db.execute("INSERT OR REPLACE INTO recovery_state VALUES (?,?)",
                                (key,encoded(value)))

    def _fills(self,start,end):
        return [json.loads(row[0]) for row in self.journal.db.execute(
            "SELECT payload FROM broker_fills WHERE filled_at_us>? AND filled_at_us<=? ORDER BY filled_at_us,id",
            (start,end))]

    def _prefix_matches(self,cp):
        return digest(self._fills(cp["baseline_us"],cp["through_us"]))==cp["fills_sha256"]

    def bootstrap(self,*,snapshot,now,through_us,baseline_verified):
        """Explicit reviewed fresh start. Never silently erase prior recovery."""
        if (baseline_verified is not True or not self._flat(snapshot,now) or self.journal.pending() or
                type(through_us) is not int or through_us!=int(snapshot["captured_at"]*1_000_000) or
                not self._coverage(through_us,now)):
            raise ValueError("unverified_settlement_baseline")
        with self.journal.db:
            if self._checkpoint() is not None or self.recovery.recovery() is not None:
                raise ValueError("settlement_already_initialized")
            state=RecoveryState(self.journal.account)
            self._put(self.recovery.RECOVERY_KEY,{"schema":1,"state":asdict(state)})
            self._put(KEY,dict(schema=1,account_id=self.journal.account,
                               sequence=0,through_us=through_us,baseline_us=through_us,
                               fills_sha256=digest([]),observed_at=now))
        return {"status":"initialized","execution_effect":"none"}

    def advance(self,*,snapshot,now,through_us,episodes,complete_final_coverage):
        """Enroll ordered verified episodes, rejecting omitted or overlapping fills.

        Each episode item contains settle_episode arguments plus a separately
        verified market_recovered flag. Complete final coverage is a trusted
        commissioning assertion, not inferred from an empty wallet response.
        """
        try:
            cp=self._checkpoint()
            state=self.recovery.recovery()
            if (cp is None or state is None or cp["sequence"]!=state.last_sequence or
                    complete_final_coverage is not True or not self._flat(snapshot,now) or
                    self.journal.pending() or type(through_us) is not int or
                    not cp["through_us"]<=through_us<=int(snapshot["captured_at"]*1_000_000) or
                    not self._coverage(through_us,now) or not self._prefix_matches(cp)):
                raise ValueError("checkpoint_not_ready")
            if not isinstance(episodes,list) or len(episodes)>100:
                raise ValueError("invalid_episode_batch")
            actual=self._fills(cp["through_us"],through_us)
            actual_by_id={r["id"]:r for r in actual}
            covered=set()
            cursor=cp["through_us"]
            receipts=[]
            for item in episodes:
                args=dict(item["settlement"])
                ep=args["episode"]
                if (args["account_id"]!=self.journal.account or ep["sequence"]!=state.last_sequence+1 or
                        not cursor<=ep["start_us"]<ep["end_us"]<=through_us):
                    raise ValueError("episode_sequence_or_boundary")
                cursor=ep["end_us"]
                for fill in args["fills"]:
                    fid=fill["id"]
                    if fid in covered or actual_by_id.get(fid)!=fill:
                        raise ValueError("unverified_or_duplicate_fill")
                    covered.add(fid)
                for oid in [ep["entry_order_id"],*ep["exit_order_ids"]]:
                    if self.journal.owned_order(oid) is None:
                        raise ValueError("unowned_settlement_order")
                result=settle_episode(**args)
                if result.get("status")!="verified":
                    raise ValueError("episode_settlement_unverified")
                next_state,reason=apply_close(state,**{k:result[k] for k in (
                    "account_id","symbol","sequence","net_pnl","initial_risk_usd","reconciled","fully_closed")},
                    market_recovered=item.get("market_recovered") is True)
                if next_state.last_sequence!=state.last_sequence+1:
                    raise ValueError("episode_not_enrolled")
                state=next_state
                receipts.append((ep["sequence"],dict(episode_sha256=digest(ep),
                    settlement_sha256=digest(result),net_pnl=result["net_pnl"],reason=reason)))
            if covered!=set(actual_by_id):
                raise ValueError("unaccounted_broker_fills")
            with self.journal.db:
                if self._checkpoint()!=cp:
                    raise ValueError("checkpoint_changed")
                for seq,receipt in receipts:
                    key="v32_settlement_receipt:"+str(seq)
                    if self.journal.state(key) is not None:
                        raise ValueError("duplicate_settlement_receipt")
                    self._put(key,receipt)
                self._put(self.recovery.RECOVERY_KEY,{"schema":1,"state":asdict(state)})
                self._put(KEY,dict(schema=1,account_id=self.journal.account,
                    sequence=state.last_sequence,through_us=through_us,baseline_us=cp["baseline_us"],
                    fills_sha256=digest(self._fills(cp["baseline_us"],through_us)),observed_at=now))
            return dict(status="advanced",enrolled=len(receipts),sequence=state.last_sequence,
                        risk_multiplier=str(state.multiplier),execution_effect="none")
        except (ValueError,KeyError,TypeError,ArithmeticError,AttributeError):
            return dict(status="withheld",reason="settlement_evidence_incomplete",execution_effect="none")

    def ready(self,snapshot,sequence,now):
        """Read-only callback for execution policy, including its own reservation.

        Requires coverage through the exact authenticated flat snapshot and no
        newly observed fills after the checkpoint. Pending intent uniqueness is
        enforced separately by the existing durable executor.
        """
        try:
            cp=self._checkpoint(); state=self.recovery.recovery()
            if (cp is None or state is None or sequence!=state.last_sequence or
                    sequence!=cp["sequence"] or not self._flat(snapshot,now) or
                    not 0<=now-cp["observed_at"]<=30 or
                    cp["through_us"]<int(snapshot["captured_at"]*1_000_000) or
                    not self._coverage(cp["through_us"],now) or not self._prefix_matches(cp)):
                return False
            through=self.journal.state("broker_history")["through_us"]
            return not self._fills(cp["through_us"],through)
        except (ValueError,KeyError,TypeError,ArithmeticError,AttributeError):
            return False
