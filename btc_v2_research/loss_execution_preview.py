"""V3.2 execution-shaped proposals only; no transmission or authorization.

Do not modify the authenticated sizing map to bypass V3.1's exact-size
invariant. A reviewed executor change is required before reduced sizing
can become an actual entry. Stop candidates are restricted to existing
owned stop amendments or reduce-only exits, never target changes.
"""
from decimal import Decimal
from btc_v2_research.loss_intelligence_shadow import verified_shadow_protection
from btc_v2_research.loss_recovery_intelligence import finite


def _withheld(reason):
    return dict(status="withheld", reason=reason, execution_effect="none")


def preview_stop(*, journal, snapshot, recovery, proposal, now):
    if proposal.get("status") != "shadow_proposal" or proposal.get("action") not in ("tighten","exit"):
        return _withheld("no_actionable_stop_proposal")
    try:
        if not (0 <= now-snapshot["captured_at"] <= 30 and 0 <= now-snapshot["quote_at"] <= 10):
            return _withheld("stale_snapshot_or_quote")
        if snapshot["binding"].btc_id != journal.account:
            return _withheld("account_mismatch")
        if not verified_shadow_protection(journal,snapshot,recovery):
            return _withheld("protection_lineage_unverified")
        state=journal.state("position")
        if (not state or not state.get("entry_intent") or not state.get("initial_risk") or
                finite(state["initial_risk"]) <= 0 or state.get("legacy_recovery_policy")=="preserve_until_flat"):
            return _withheld("initial_risk_or_position_unverified")
        size=snapshot["positions"][0]["size"]
        if type(size) is not int or size==0 or size*state["direction"]<=0 or abs(size)>state["maximum_size"]:
            return _withheld("invalid_position_scope")
        mark=finite(snapshot["mark"])
        stop=next(o for o in snapshot["orders"] if o["stop_order_type"]=="stop_loss_order")
        old=finite(stop["stop_price"])
        if min(old,mark)<=0 or (mark-old)*size<=0:
            return _withheld("exchange_stop_crossed_or_invalid")
        if proposal["action"]=="tighten":
            trigger=finite(proposal["stop"])
            if trigger<=0 or trigger%Decimal("0.1") or (trigger-old)*size<=0 or (mark-trigger)*size<=0:
                return _withheld("unsafe_stop_change")
            fields=dict(order_id=stop["id"],trigger=str(trigger))
            action="amend"
        else:
            if proposal.get("reason")!="confirmed_loss_invalidation" or type(proposal.get("adverse_count")) is not int or proposal["adverse_count"]<2:
                return _withheld("exit_confirmation_unverified")
            fields=dict(side="sell" if size>0 else "buy",size=abs(size))
            action="exit"
        return dict(status="execution_preview", action=action, fields=fields,
                    execution_effect="none")
    except (KeyError,TypeError,ValueError,ArithmeticError,AttributeError,StopIteration):
        return _withheld("invalid_stop_evidence")


def preview_entry(*, journal, snapshot, recovery, proposal, now):
    if proposal.get("status")!="shadow_proposal":
        return _withheld("recovery_state_unavailable")
    try:
        if not (0<=now-snapshot["captured_at"]<=30 and 0<=now-snapshot["quote_at"]<=10):
            return _withheld("stale_snapshot_or_quote")
        if snapshot["binding"].btc_id!=journal.account or not all(snapshot["identity"].get(k) is True for k in
                ("account_identity_verified","parent_membership_verified","gold_main_isolation_verified")):
            return _withheld("account_identity_unverified")
        if recovery.get("status")!="flat" or snapshot["positions"] or snapshot["orders"] or journal.pending():
            return _withheld("flat_state_unverified")
        sizing=snapshot["sizing"]
        baseline=sizing["quantity"]
        q=proposal["quantity"]
        if (type(q) is not int or type(baseline) is not int or not 0<=q<=baseline
                or sizing["leverage"]!=20 or sizing["entry_sizing_verified"] is not True
                or snapshot["sizing_by_allocation"].get(sizing["allocation"])!=sizing):
            return _withheld("invalid_recovery_quantity")
        return dict(status="execution_preview", action="entry_size",
                    baseline_quantity=baseline, proposed_quantity=q,
                    requires_executor_change=q!=baseline, execution_effect="none")
    except (KeyError,TypeError,ValueError,ArithmeticError,AttributeError):
        return _withheld("invalid_entry_evidence")
