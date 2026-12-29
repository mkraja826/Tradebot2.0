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
    strategy=intent.get("strategy")
    dual=strategy in ("fib_1h","fib_1h_15m")
    rr=10 if dual else 3
    if distance<=0 or sign*(tp-p)!=rr*distance:
        raise ValueError(f"Fixed {rr}R bracket required")
    if dual:
        import re
        impulse=intent.get("impulse_key")
        if not isinstance(impulse,str) or not re.fullmatch(r"-?1:[0-9]+",impulse):
            raise ValueError("Invalid Fibonacci impulse")
        if snapshot.leverage!=20:
            raise ValueError("Dual Fibonacci requires 20x")
        q=Decimal(size)*snapshot.contract_size
        mark=snapshot.mark
        slip=(mark+sl)*Decimal("0.0001")
        if abs(mark-p)>p*Decimal("0.0001"):
            raise ValueError("Quote moved beyond entry tolerance")
        if q*p>snapshot.equity*10:
            raise ValueError("Fibonacci 50% allocation exceeded")
        risk=q*(sign*(mark-sl)+slip+Decimal("0.0005")*(mark+sl+slip))
        margin=q*(mark/snapshot.leverage+Decimal("0.0005")*(mark+sl+slip))
        if risk>snapshot.equity*Decimal("0.05") or margin>snapshot.available_margin:
            raise ValueError("Fibonacci risk or margin changed")
    if not (sign*(snapshot.mark-sl)>0 and sign*(tp-snapshot.mark)>0):
        raise ValueError("Bracket does not surround current mark")
    payload = dict(product_id=snapshot.product_id,side=side,size=size,
        order_type="market_order",reduce_only=False,client_order_id=cid,
        bracket_stop_loss_price=format(sl,"f"),bracket_take_profit_price=format(tp,"f"),
        bracket_stop_trigger_method="mark_price")

    if strategy == "ema_multiframe_volumatic_v42" or dual:
        payload["strategy"] = strategy
    if dual:
        # Local ledger metadata. DemoExecution explicitly constructs the exchange wire fields.
        payload["impulse_key"] = impulse
    return payload
