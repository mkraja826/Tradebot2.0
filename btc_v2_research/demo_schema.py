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


def sizing_inputs(*,binding,wallet_rows,verified_contract,verified_equity,price):
    """Accept independently verified normalized values, never infer FX or units."""
    binding.check_wallet(wallet_rows)
    p=verified_contract
    if p.get("symbol")!="BTCUSD" or p.get("linear") is not True or p.get("contract_unit")!="BTC" or p.get("active") is not True:
        raise ValueError("unsupported contract")
    if p.get("quote_currency")!="USD" or verified_equity.get("currency")!="USD":
        raise ValueError("verified USD conversion required")
    if verified_equity.get("account_id")!=binding.btc_id:
        raise ValueError("equity account mismatch")
    equity=number(verified_equity["equity"])
    available=number(verified_equity["available"])
    mark=number(price)
    if min(equity,available,mark)<=0 or available>equity:
        raise ValueError("invalid equity or price")
    from btc_v2_research.demo_execution_contract import size_contracts,ALLOCATION,LEVERAGE
    if number(p["max_leverage"])<LEVERAGE or available<equity*ALLOCATION:
        raise ValueError("insufficient available margin or leverage")
    quantity=size_contracts(equity,mark,p["contract_value"],p["lot_size"])
    return dict(quantity=str(quantity),equity_usd=str(equity),margin_budget_usd=str(equity*ALLOCATION),leverage=LEVERAGE,execution_eligible=False)
