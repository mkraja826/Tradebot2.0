"""Assess legacy BTC takeover; never adopt orders or authorize writes."""
from decimal import Decimal

def assess(*, positions, orders, legacy_stopped, identity_verified, mark):
    if identity_verified is not True:
        return dict(reason="identity_unverified", takeover_candidate=False, execution_eligible=False)
    if legacy_stopped is not True:
        return dict(reason="legacy_worker_active", takeover_candidate=False, execution_eligible=False)
    return inspect_protection(positions=positions, orders=orders, mark=mark)


def inspect_protection(*, positions, orders, mark):
    """Structural inspection only; does not establish identity or authorize takeover."""
    def result(reason, ready=False):
        return dict(reason=reason, takeover_candidate=ready, execution_eligible=False)
    try:
        if not isinstance(positions,list) or not isinstance(orders,list):
            return result("invalid_snapshot")
        mark=Decimal(str(mark))
        if not mark.is_finite() or mark<=0:
            return result("invalid_mark")
        active=[]
        for p in positions:
            size=Decimal(str(p["size"]))
            if not size.is_finite() or size!=size.to_integral_value():
                return result("invalid_size")
            if size:
                if p["symbol"]!="BTCUSD" or p["product_id"]!=84:
                    return result("foreign_position")
                active.append(size)
        if not active:
            return result("flat" if not orders else "outstanding_orders",not orders)
        if len(active)!=1 or len(orders)!=1:
            return result("ambiguous_protection")
        size=active[0]
        o=orders[0]
        if (o["symbol"]!="BTCUSD" or o["product_id"]!=84 or
            o["reduce_only"] is not True or o["side"]!=("sell" if size>0 else "buy") or
            o["kind"]!="stop" or o["trigger_method"]!="mark_price" or
            Decimal(str(o["size"]))!=abs(size) or type(o["id"]) is not int or o["id"]<=0):
            return result("protection_unverified")
        trigger=Decimal(str(o["trigger"]))
        if not trigger.is_finite() or trigger<=0 or (size>0 and trigger>=mark) or (size<0 and trigger<=mark):
            return result("invalid_stop_trigger")
        return result("protected_position_candidate",True)
    except (KeyError,TypeError,ValueError,ArithmeticError):
        return result("invalid_snapshot")
