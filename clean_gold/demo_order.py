"""Pure Delta demo bracket payload builder. No network or order submission."""
from decimal import Decimal

def bracket_payload(intent,snapshot):
    if intent.get("scope")!="demo" or intent.get("symbol")!="XAUTUSD" or intent.get("status")!="planned":
        raise ValueError("Demo Gold intent required")
    if intent["product_id"]!=snapshot.product_id or not snapshot.flat:
        raise ValueError("Product mismatch or existing position")
    side=intent["side"];size=intent["size"];cid=intent["client_order_id"]
    if side not in ("buy","sell") or type(size) is not int or size<=0:
        raise ValueError("Invalid order quantity or side")
    if not isinstance(cid,str) or not cid.startswith("cg-") or len(cid)>32:
        raise ValueError("Invalid client identifier")
    if Decimal(size)<snapshot.min_lots or Decimal(size)%snapshot.lot_step:
        raise ValueError("Invalid lot increment")
    p,sl,tp=(Decimal(str(intent[k])) for k in ("reference_price","stop_loss","take_profit"))
    if any(not x.is_finite() or x<=0 or x%snapshot.tick_size for x in (p,sl,tp)):
        raise ValueError("Invalid bracket price")
    sign=1 if side=="buy" else -1
    distance=sign*(p-sl)
    from .v43 import STRATEGY, REWARD, risk_sizing
    is_v43=intent.get("strategy")==STRATEGY
    rr=REWARD if is_v43 else 3
    if distance<=0 or sign*(tp-p)!=rr*distance:
        raise ValueError("Fixed strategy bracket required")
    if not (sign*(snapshot.mark-sl)>0 and sign*(tp-snapshot.mark)>0):
        raise ValueError("Bracket does not surround current mark")
    if is_v43:
        max_lots=risk_sizing(snapshot,sl)["lots"]
        size=min(size,int(max_lots))
        if size<=0 or size<snapshot.min_lots or Decimal(size)%snapshot.lot_step:
            raise ValueError("Fresh V4.3 risk budget insufficient")
    payload = dict(product_id=snapshot.product_id,side=side,size=size,
        order_type="market_order",reduce_only=False,client_order_id=cid,
        bracket_stop_loss_price=format(sl,"f"),bracket_take_profit_price=format(tp,"f"),
        bracket_stop_trigger_method="mark_price")

    if intent.get("strategy") in ("ema_multiframe_volumatic_v42",STRATEGY):
        payload["strategy"] = intent["strategy"]
    return payload
