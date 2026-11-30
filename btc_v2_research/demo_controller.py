"""Single-cycle autonomous decision controller, commissioning only."""
from btc_v2_research.demo_preflight import preflight
from btc_v2_research.demo_reconcile import reconcile
from btc_v2_research.demo_protection import plan
from btc_v2_research.regime_selector import select

def cycle(*,snapshot,owned_ids,pending,context,weighted,protection=None):
    def result(action,reason,**details):
        return dict(action=action,reason=reason,execution_eligible=False,**details)
    try:
        checked=preflight(**snapshot)
        state=reconcile(snapshot["positions"],snapshot["orders"],owned_ids)
        if state["state"]=="blocked":
            return result("blocked",state["reason"])
        if pending:
            return result("reconcile_pending","unresolved_order_intent",position_state=state["state"])
        if state["state"] in ("manage_position","repair_protection"):
            if protection is None:
                return result("repair_required","missing_verified_protection_context")
            if str(protection["size"])!=state["size"]:
                from decimal import Decimal
                if Decimal(str(protection["size"]))!=Decimal(state["size"]):
                    return result("blocked","position_size_mismatch")
            return result("manage_position",state["reason"],protection=plan(**protection))
        if state["state"]!="flat":
            return result("reconcile_orders",state["reason"])
        decision=select(context,weighted)
        if decision.get("side") not in (-1,1):
            return result("scan",decision.get("reason","no_entry"),decision=decision)
        return result("propose_entry","commissioning_only",side=decision["side"],quantity=checked["proposed_quantity"],decision=decision)
    except (ValueError,KeyError,TypeError,ArithmeticError):
        return result("blocked","invalid_commissioning_input")
