"""Opt-in V3.2 execution policy, with independent recomputation of entry size.

The default service does not construct this policy. The settlement readiness
callback must be supplied by a commissioned, account-bound closure adapter.
Missing or stale settlement cannot silently revert to full risk. No broker I/O.
"""
from btc_v2_research.loss_intelligence_shadow import LossIntelligenceShadow
from btc_v2_research.loss_execution_preview import preview_entry, preview_stop


class LossExecutionPolicy:
    def __init__(self, journal, *, settlement_ready=None):
        self.journal = journal
        self.shadow = LossIntelligenceShadow(journal)
        self.settlement_ready = settlement_ready

    def entry(self, *, snapshot, recovery, stop, now):
        state = self.shadow.state.recovery()
        if state is None or self.settlement_ready is None:
            return {"status":"withheld","reason":"settlement_checkpoint_unavailable"}
        # The callback must prove all closes through the current flat snapshot
        # have been reconciled and enrolled in this specific sequence.
        if self.settlement_ready(snapshot, state.last_sequence, now) is not True:
            return {"status":"withheld","reason":"settlement_not_current"}
        product = snapshot["product"]
        proposal = self.shadow.observe_entry(sizing=snapshot["sizing"],
            mark=snapshot["mark"],stop=stop,contract_value=product["contract_value"],
            taker_fee=product["taker_commission_rate"],slippage_fraction="0.001")
        return preview_entry(journal=self.journal,snapshot=snapshot,
                            recovery=recovery,proposal=proposal,now=now)

    def entry_matches(self, *, snapshot, fields, now):
        """Recompute from authenticated baseline and durable state, not caller size."""
        try:
            result = self.entry(snapshot=snapshot,recovery={"status":"flat"},
                                stop=fields["stop"],now=now)
            return (result.get("status")=="execution_preview" and
                    type(fields.get("size")) is int and fields["size"]>0 and
                    fields["size"]==result["proposed_quantity"])
        except Exception:
            return False

    def stop(self, *, snapshot, recovery, market, now):
        from btc_v2_research.loss_intelligence_shadow import verified_shadow_protection
        proposal = self.shadow.observe_position(snapshot=snapshot,market=market,
            saved=self.journal.state("position"),
            protected=verified_shadow_protection(self.journal,snapshot,recovery),now=now)
        return preview_stop(journal=self.journal,snapshot=snapshot,recovery=recovery,
                            proposal=proposal,now=now)
