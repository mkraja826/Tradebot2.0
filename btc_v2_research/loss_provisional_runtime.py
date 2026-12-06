"""Optional BTC provisional settlement bridge. Default service remains disabled."""
from btc_v2_research.loss_settlement_runtime import SettlementRuntime
from btc_v2_research.loss_provisional_settlement import ProvisionalCheckpoint


class ProvisionalRuntime(SettlementRuntime):
    def __init__(self,journal,*,broker_history,clock,finalized_source=None):
        super().__init__(journal,broker_history=broker_history,
                         finalized_source=finalized_source,clock=clock)
        self.checkpoint=ProvisionalCheckpoint(journal)

    def refresh(self,snapshot):
        """No wallet/funding network dependency on the entry-critical path."""
        self._ready_snapshot=None
        withheld=dict(status="withheld",execution_effect="none")
        try:
            now=self.clock()
            if not self.checkpoint._flat(snapshot,now) or self.journal.pending():
                return dict(withheld,reason="flat_snapshot_unverified")
            if self.checkpoint._checkpoint() is None:
                return dict(withheld,reason="explicit_baseline_required")
            if self.broker_history.sync().get("current") is not True:
                return dict(withheld,reason="broker_history_not_current")
            result=self.checkpoint.advance_provisional(snapshot=snapshot,now=self.clock())
            if result.get("status")!="advanced":return result
            ready=self.checkpoint.ready(snapshot,result["sequence"],self.clock())
            if ready:
                self._ready_snapshot=(snapshot["captured_at"],snapshot["quote_at"],result["sequence"])
            return dict(result,ready=ready)
        except Exception:
            return dict(withheld,reason="provisional_refresh_failed")

    def reconcile_funding(self):
        """Separate, bounded finality source call; not required for next entry.

        Caller must schedule this outside the entry-critical refresh. Only
        commissioned AuditedSettlementSource evidence may restore risk.
        """
        try:
            from btc_v2_research.loss_settlement_evidence import AuditedSettlementSource
            cp=self.checkpoint._checkpoint()
            if cp is None or not cp["pending"]:
                return dict(status="nothing_pending",execution_effect="none")
            if not isinstance(self.finalized_source,AuditedSettlementSource):
                return dict(status="withheld",reason="finality_source_uncommissioned",execution_effect="none")
            anchor=cp["final_state"]["last_sequence"]
            # Ask only for the next ordered prefix; source must attest it fully.
            scope=dict(account_id=self.journal.account,after_us=cp["baseline_us"],
                       through_us=cp["through_us"],after_sequence=anchor)
            result=self.finalized_source(**scope)
            if (any(result.get(k)!=v for k,v in scope.items()) or
                    result.get("complete_final_coverage") is not True or not result.get("episodes")):
                return dict(status="withheld",reason="funding_finality_pending",execution_effect="none")
            self._ready_snapshot=None
            return self.checkpoint.finalize_prefix(finalized=result["episodes"])
        except Exception:
            return dict(status="withheld",reason="funding_reconciliation_failed",execution_effect="none")
