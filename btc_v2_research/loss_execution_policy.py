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

    def _entry_proposal(self, *, snapshot, stop, now):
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
        return proposal

    def entry(self, *, snapshot, recovery, stop, now):
        proposal = self._entry_proposal(snapshot=snapshot,stop=stop,now=now)
        if proposal.get("status") == "withheld":
            return proposal
        return preview_entry(journal=self.journal,snapshot=snapshot,
                            recovery=recovery,proposal=proposal,now=now)

    def entry_matches(self, *, snapshot, fields, now):
        """Recompute from authenticated baseline and durable state, not caller size."""
        try:
            # The executor may already have reserved its own intent at the
            # second authorization check. Its durable claim enforces uniqueness.
            # Do not require an empty pending list here; never bypass it in entry().
            sizing=snapshot["sizing"]
            if (snapshot["positions"] or snapshot["orders"] or
                    snapshot["binding"].btc_id!=self.journal.account or
                    not 0<=now-snapshot["captured_at"]<=30 or not 0<=now-snapshot["quote_at"]<=10 or
                    sizing["leverage"]!=20 or sizing["entry_sizing_verified"] is not True or
                    snapshot["sizing_by_allocation"].get(sizing["allocation"])!=sizing or
                    not all(snapshot["identity"].get(k) is True for k in (
                        "account_identity_verified","parent_membership_verified","gold_main_isolation_verified"))):
                return False
            result = self._entry_proposal(snapshot=snapshot,stop=fields["stop"],now=now)
            return (result.get("status")=="shadow_proposal" and
                    type(fields.get("size")) is int and 0<fields["size"]<=sizing["quantity"] and
                    fields["size"]==result["quantity"])
        except Exception:
            return False

    def stop(self, *, snapshot, recovery, market, now):
        from btc_v2_research.loss_intelligence_shadow import verified_shadow_protection
        proposal = self.shadow.observe_position(snapshot=snapshot,market=market,
            saved=self.journal.state("position"),
            protected=verified_shadow_protection(self.journal,snapshot,recovery),now=now)
        return preview_stop(journal=self.journal,snapshot=snapshot,recovery=recovery,
                            proposal=proposal,now=now)
