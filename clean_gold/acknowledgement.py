"""Pure acknowledgement parser; no network, retries or order submission."""
from dataclasses import dataclass
from decimal import Decimal
from .delta_mapping import integer

@dataclass(frozen=True)
class Acknowledgement:
    order_id:int
    client_id:str
    state:str
    filled:int
    remaining:int
    average_fill:Decimal|None

def acknowledge(payload,row):
    for key in ("product_id","side","client_order_id","reduce_only"):
        if row[key]!=payload[key]:raise ValueError("Order identity mismatch")
    oid=row["id"]
    if type(oid) is not int or oid<=0:raise ValueError("Invalid order ID")
    q=integer(row["size"]);left=integer(row["unfilled_size"])
    if q!=payload["size"] or q<=0 or not 0<=left<=q:raise ValueError("Invalid quantity")
    state=row["state"]
    if state not in ("open","pending","closed","cancelled","canceled"):
        raise ValueError("Unknown order state")
    if state=="closed" and left:raise ValueError("Inconsistent closed order")
    filled=q-left
    avg=None
    if filled:
        avg=Decimal(str(row["average_fill_price"]))
        if not avg.is_finite() or avg<=0:raise ValueError("Invalid fill price")
    return Acknowledgement(oid,row["client_order_id"],state,filled,left,avg)

def resolve_duplicate(payload,existing_row):
    """Validate a previously observed matching order, never resubmit it."""
    return acknowledge(payload,existing_row)
