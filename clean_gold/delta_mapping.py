"""Map supplied Delta demo responses using existing repository field conventions."""
from decimal import Decimal
from .normalization import normalize

def integer(value):
    if isinstance(value,bool):raise ValueError("Invalid integer")
    d=Decimal(str(value))
    if not d.is_finite() or d!=d.to_integral_value():raise ValueError("Invalid integer")
    return int(d)

def map_observation(*,wallet,product,positions,ticker,expected_account_id,
                    expected_product_id,leverage,lot_step,min_lots,environment):
    usd=[r for r in wallet["result"] if r.get("asset_symbol")=="USD"]
    if len(usd)!=1:raise ValueError("Expected one USD wallet")
    if (product.get("id")!=expected_product_id or product.get("symbol")!="XAUTUSD"
        or product.get("contract_unit_currency")!="XAUT"
        or product.get("settling_asset",{}).get("symbol")!="USD"
        or product.get("quoting_asset",{}).get("symbol")!="USD"
        or product.get("notional_type")!="vanilla"):
        raise ValueError("Unexpected product")
    if ticker.get("symbol")!="XAUTUSD" or ticker.get("product_id")!=expected_product_id:
        raise ValueError("Unexpected ticker")
    if (isinstance(positions,dict) and set(positions)=={"entry_price","size"}
        and type(positions["size"]) is int and positions["size"]==0
        and (positions["entry_price"] is None or Decimal(str(positions["entry_price"]))==0)):
        rows=[]
    else:rows=[positions] if isinstance(positions,dict) else positions
    if not isinstance(rows,list):raise ValueError("Invalid positions")
    if any(integer(r["product_id"])!=expected_product_id for r in rows):
        raise ValueError("Unexpected position product")
    live=[r for r in rows if integer(r["size"])!=0]
    if len(live)>1 or (live and live[0].get("margin_mode")!="isolated"):
        raise ValueError("Unexpected position mode")
    return normalize(environment=environment,expected_account_id=expected_account_id,
        account_id=str(usd[0]["user_id"]),product_id=expected_product_id,symbol="XAUTUSD",
        equity=wallet["meta"]["net_equity"],available_margin=usd[0]["available_balance"],
        mark=ticker["mark_price"],tick_size=product["tick_size"],contract_size=product["contract_value"],
        lot_step=lot_step,min_lots=min_lots,signed_size=integer(live[0]["size"]) if live else 0,
        leverage=leverage)
