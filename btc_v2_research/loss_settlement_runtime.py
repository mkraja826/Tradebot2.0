"""Optional settlement bridge for the BTC V3.2 single-worker runtime.

The finality/episode source is deliberately injected, not inferred from a
successful wallet read. The default deployed V3.1 service does not enable
this bridge. No order transmission, no automatic checkpoint bootstrap.
"""
import time
from btc_v2_research.loss_settlement_checkpoint import SettlementCheckpoint


class SettlementRuntime:
    def __init__(self,journal,*,broker_history,finalized_source,clock=time.time):
        self.journal=journal
        self.broker_history=broker_history
        self.finalized_source=finalized_source
        self.clock=clock
        self.checkpoint=SettlementCheckpoint(journal)
        self._ready_snapshot=None

    def ready(self,snapshot,sequence,now):
        # Read-only; execution performs this check repeatedly before sending.
        return (self._ready_snapshot==(snapshot.get('captured_at'),snapshot.get('quote_at'),sequence)
                and self.checkpoint.ready(snapshot,sequence,now))

    def refresh(self,snapshot):
        """Advance only for a fresh, authenticated flat snapshot.

        Broker history must be collected AFTER the snapshot, to cover its
        exact timestamp. A commissioned finality source must provide
        complete attribution of all episodes through that boundary.
        """
        self._ready_snapshot=None
        withheld=dict(status="withheld",execution_effect="none")
        try:
            now=self.clock()
            if snapshot["positions"] or snapshot["orders"]:
                return dict(withheld,reason="position_or_orders_present")
            if self.journal.pending() or not self.checkpoint._flat(snapshot,now):
                return dict(withheld,reason="flat_snapshot_unverified")
            cp=self.checkpoint._checkpoint()
            if cp is None:
                return dict(withheld,reason="explicit_baseline_required")
            if self.finalized_source is None:
                return dict(withheld,reason="finality_source_uncommissioned")
            through=int(snapshot["captured_at"]*1_000_000)
            observed=self.broker_history.sync()
            if observed.get("current") is not True:
                return dict(withheld,reason="broker_history_not_current")
            if not self.checkpoint._coverage(through,self.clock()):
                return dict(withheld,reason="broker_history_does_not_cover_snapshot")
            evidence=self.finalized_source(
                account_id=self.journal.account,after_us=cp["through_us"],
                through_us=through,after_sequence=cp["sequence"])
            if (evidence.get("account_id")!=self.journal.account or
                    evidence.get("after_us")!=cp["through_us"] or
                    evidence.get("through_us")!=through or
                    evidence.get("after_sequence")!=cp["sequence"] or
                    evidence.get("complete_final_coverage") is not True):
                return dict(withheld,reason="settlement_finality_or_scope_unverified")
            now=self.clock()
            result=self.checkpoint.advance(snapshot=snapshot,now=now,through_us=through,
                episodes=evidence["episodes"],complete_final_coverage=True)
            if result.get("status")!="advanced":
                return result
            ready=self.checkpoint.ready(snapshot,result["sequence"],self.clock())
            if ready:
                self._ready_snapshot=(snapshot["captured_at"],snapshot["quote_at"],result["sequence"])
            return dict(result,ready=ready)
        except Exception:
            return dict(withheld,reason="settlement_refresh_failed")
