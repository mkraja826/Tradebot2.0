"""Normalized exchange state classification; never submits orders."""
from decimal import Decimal
from btc_v2_research.demo_execution_contract import SYMBOL

def reconcile(positions,orders,owned_ids):
    def result(state,reason,**kwargs):
        return dict(state=state,reason=reason,execution_eligible=False,**kwargs)
    try:
        if not isinstance(positions,list) or not isinstance(orders,list):
            raise ValueError("invalid snapshot")
        active=[]
        for p in positions:
            size=Decimal(str(p["size"]))
            if not size.is_finite():
                raise ValueError("invalid size")
            if size:
                if p["symbol"]!=SYMBOL:
                    return result("blocked","foreign_position")
                active.append((p,size))
        ids=set()
        for o in orders:
            oid=o["client_order_id"]
            if not oid or oid in ids or o["symbol"]!=SYMBOL or oid not in owned_ids:
                return result("blocked","unknown_or_duplicate_order")
            ids.add(oid)
        if len(active)>1:
            return result("blocked","multiple_positions")
        if not active:
            return result("reconcile_orders","outstanding_orders") if orders else result("flat","no_position_or_orders")
        p,size=active[0]
        side="sell" if size>0 else "buy"
        stops=[]
        for o in orders:
            if o.get("reduce_only") is not True or o.get("side")!=side:
                return result("blocked","unexpected_position_order")
            if o.get("kind")=="stop":
                qty=Decimal(str(o["size"]))
                if qty.is_finite() and qty==abs(size):
                    stops.append(o)
        return result("manage_position" if len(stops)==1 else "repair_protection",
                      "single_matching_stop" if len(stops)==1 else "stop_missing_or_ambiguous",
                      size=str(size))
    except (KeyError,TypeError,ValueError,ArithmeticError):
        return result("blocked","invalid_exchange_snapshot")
