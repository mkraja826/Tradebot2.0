"""Normalized commissioning contract; exchange schema mapping is separate."""
from decimal import Decimal
from btc_v2_research.demo_execution_contract import verify_identity,size_contracts,SYMBOL,LEVERAGE

def preflight(*,identity,expected_id,expected_parent,endpoint,product,equity,price,positions,orders):
    verify_identity(identity,expected_id,expected_parent,endpoint)
    if product.get("symbol")!=SYMBOL or product.get("linear") is not True or product.get("contract_unit")!="BTC" or product.get("active") is not True:
        raise ValueError("unsupported BTC contract")
    if Decimal(str(product["max_leverage"]))<LEVERAGE:
        raise ValueError("20x leverage unavailable")
    if not isinstance(positions,list) or not isinstance(orders,list):
        raise ValueError("unverified exchange state")
    for row in positions:
        size=Decimal(str(row["size"]))
        if not size.is_finite() or (size!=0 and row.get("symbol")!=SYMBOL):
            raise ValueError("unexpected position")
    if any(row.get("symbol")!=SYMBOL for row in orders):
        raise ValueError("unexpected open order")
    if any(Decimal(str(row["size"]))!=0 for row in positions) or orders:
        return {"entry_allowed":False,"reason":"reconciliation_required"}
    quantity=size_contracts(equity,price,product["contract_value"],product["lot_size"])
    return {"entry_allowed":False,"reason":"commissioning_only","proposed_quantity":str(quantity),"leverage":LEVERAGE,"symbol":SYMBOL}
