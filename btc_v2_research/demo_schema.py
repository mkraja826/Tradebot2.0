"""Partial Delta response normalization; unverified contract and equity mapping disabled."""
from decimal import Decimal

def number(value):
    if isinstance(value,bool):
        raise ValueError("invalid numeric field")
    result=Decimal(str(value))
    if not result.is_finite():
        raise ValueError("nonfinite numeric field")
    return result

def positions(rows,products):
    if not isinstance(rows,list):
        raise ValueError("invalid position response")
    result=[]
    seen=set()
    for row in rows:
        pid=str(row["product_id"])
        if pid in seen or pid not in products:
            raise ValueError("unknown or duplicate position product")
        seen.add(pid)
        symbol=products[pid]
        if row.get("product_symbol",symbol)!=symbol:
            raise ValueError("position symbol mismatch")
        result.append(dict(symbol=symbol,size=str(number(row["size"]))))
    return result

def orders(rows,products):
    if not isinstance(rows,list):
        raise ValueError("invalid order response")
    result=[]
    seen=set()
    for row in rows:
        pid=str(row["product_id"])
        oid=str(row["id"])
        if pid not in products or oid in seen:
            raise ValueError("unknown product or duplicate order")
        seen.add(oid)
        symbol=products[pid]
        if row.get("product_symbol",symbol)!=symbol:
            raise ValueError("order symbol mismatch")
        if row["side"] not in ("buy","sell") or type(row["reduce_only"]) is not bool:
            raise ValueError("invalid order flags")
        remaining=number(row["unfilled_size"])
        if remaining<=0 or remaining>number(row["size"]):
            raise ValueError("invalid remaining order size")
        kind={"stop_loss_order":"stop","take_profit_order":"take_profit"}.get(row.get("stop_order_type"),"unknown")
        result.append(dict(symbol=symbol,client_order_id=row.get("client_order_id"),
            side=row["side"],reduce_only=row["reduce_only"],size=str(remaining),kind=kind))
    return result
