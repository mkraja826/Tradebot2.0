"""Offline demo order intent construction; no transport or submission."""
from datetime import date, datetime, timezone
from decimal import Decimal
from .order_plan import plan
from .sizing import estimate

def build_intent(*, ny_date, product_id, side, reference_price, atr, tick_size,
                 equity, available_margin, contract_size, lot_step, min_lots,
                 risk_fraction="0.01", leverage="20", atr_multiplier="1.5",
                 fee_rate="0.0005", slippage_distance="0", bar_close=None):
    if type(ny_date) is not date or type(product_id) is not int or product_id<=0:
        raise ValueError("Invalid date or product")
    if bar_close is None:
        client_id = "cg-" + ny_date.strftime("%Y%m%d")
    else:
        if not isinstance(bar_close, datetime) or bar_close.utcoffset() is None:
            raise ValueError("Timezone-aware candle required")
        client_id = "cg-" + bar_close.astimezone(
            timezone.utc
        ).strftime("%Y%m%d%H%M%S")
    bracket=plan(side,reference_price,atr,tick_size,atr_multiplier)
    sizing=estimate(equity,available_margin,bracket["reference_price"],
                    bracket["stop_distance"],contract_size,lot_step,min_lots,
                    risk_fraction,leverage,fee_rate,slippage_distance)
    if sizing["lots"]<=0:
        return {"status":"insufficient_size","execution_effect":"none"}
    if sizing["lots"]!=sizing["lots"].to_integral_value():
        raise ValueError("Integer exchange contract count required")
    return {"status":"planned","scope":"demo","symbol":"XAUTUSD",
            "ny_date":ny_date.isoformat(),"client_order_id":client_id,
            "product_id":product_id,"side":"buy" if side=="long" else "sell",
            "size":int(sizing["lots"]),"order_type":"market_order",
            "stop_loss":str(bracket["stop"]),"take_profit":str(bracket["target"]),
            "reference_price":str(bracket["reference_price"]),
            "stop_distance":str(bracket["stop_distance"]),
            "sizing":sizing,"execution_effect":"none"}
