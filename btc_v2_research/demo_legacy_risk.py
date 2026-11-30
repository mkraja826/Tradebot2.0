"""Establish original risk from authenticated, fully paginated broker evidence.

Caller supplies the exact legacy client ID from retained BTC records. A current
stop alone never establishes historical risk. No order mutation capability.
"""
import hashlib
from decimal import Decimal
from datetime import datetime
from btc_v2_research.demo_schema import number
from btc_v2_research.demo_activation import digest


def establish(*, order, fills, position, protection, client_id, account, reserved_stop, reserved_created):
    if (order.get("product_id")!=84 or order.get("client_order_id")!=client_id
            or order.get("state")!="closed" or order.get("reduce_only") is not False
            or number(order["unfilled_size"])!=0 or order.get("side") not in ("buy","sell")):
        raise ValueError("unverified_legacy_entry")
    for row in [order,*fills,*protection]:
        if (row.get("product_id")!=84 or row.get("product_symbol","BTCUSD")!="BTCUSD"
                or "user_id" in row and str(row["user_id"])!=str(account)):
            raise ValueError("legacy_evidence_account_or_product_mismatch")
    matched=[f for f in fills if str(f.get("order_id"))==str(order["id"])]
    if not matched or any(f.get("side")!=order["side"] for f in matched):
        raise ValueError("legacy_fills_not_linked")
    ids=[f["id"] for f in matched]
    if len(ids)!=len(set(ids)):
        raise ValueError("duplicate_legacy_fill")
    quantity=sum((number(f["size"]) for f in matched),Decimal(0))
    if any(number(f["size"])<=0 or number(f["price"])<=0 for f in matched):
        raise ValueError("invalid_legacy_fill")
    entry=sum((number(f["size"])*number(f["price"]) for f in matched),Decimal(0))/quantity
    size=position["size"]
    if (position.get("product_id")!=84 or quantity!=abs(size) or quantity!=number(order["size"])
            or entry!=number(position["entry"]) or entry!=number(order["average_fill_price"])
            or (size>0)!=(order["side"]=="buy")):
        raise ValueError("legacy_position_not_exact_entry")
    stop=number(order["bracket_stop_loss_price"])
    stamp=datetime.fromisoformat(order["created_at"].replace("Z","+00:00"))
    if (stamp.tzinfo is None or not 0<=stamp.timestamp()-reserved_created<=60
            or stop!=number(reserved_stop) or stop<=0 or stop%Decimal("0.1") or (entry-stop)*size<=0):
        raise ValueError("invalid_original_bracket")
    stops=[r for r in protection if r.get("stop_order_type")=="stop_loss_order"]
    if len(stops)!=1:
        raise ValueError("legacy_stop_ambiguous")
    current=stops[0]
    if (current.get("reduce_only") is not True or current.get("side")!=("sell" if size>0 else "buy")
            or number(current["unfilled_size"])!=abs(size)
            or current.get("stop_trigger_method")!="mark_price"
            or (number(current["stop_price"])-stop)*size<0):
        raise ValueError("legacy_protection_not_preserved")
    return dict(initial_risk=str(abs(entry-stop)),original_entry=str(entry),original_stop=str(stop),
                source="authenticated_btc_demo_history_and_linked_fills",
                order_sha256=hashlib.sha256(str(order["id"]).encode()).hexdigest(),
                client_id_sha256=hashlib.sha256(client_id.encode()).hexdigest(),
                fill_evidence_sha256=digest(matched),fill_count=len(matched),quantity=int(quantity),
                retained_stop_matches=True,entry_created_at=order["created_at"])
