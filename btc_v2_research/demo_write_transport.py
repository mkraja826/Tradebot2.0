"""Offline request preparation only. No network submission capability."""
import hashlib,hmac,json
from urllib.request import Request
from btc_v2_research.demo_execution_contract import DEMO_HOST

def prepare_order(*,key,secret,timestamp,product_id,verified_product_id,side,size,client_order_id,reduce_only=False):
    if not key or not secret or not isinstance(timestamp,int) or timestamp<=0:
        raise ValueError("invalid authentication inputs")
    if type(product_id) is not int or product_id<=0 or product_id!=verified_product_id:
        raise ValueError("unverified BTC product")
    if side not in ("buy","sell") or type(size) is not int or size<=0:
        raise ValueError("invalid order")
    if type(reduce_only) is not bool or not isinstance(client_order_id,str) or not client_order_id.startswith("rv3") or len(client_order_id)!=27:
        raise ValueError("invalid order identity")
    payload=dict(product_id=product_id,side=side,size=size,order_type="market_order",client_order_id=client_order_id,reduce_only=reduce_only)
    body=json.dumps(payload,separators=(",",":"),allow_nan=False)
    path="/v2/orders"
    stamp=str(timestamp)
    signature=hmac.new(secret.encode(),("POST"+stamp+path+body).encode(),hashlib.sha256).hexdigest()
    return Request(DEMO_HOST+path,data=body.encode(),method="POST",headers={"api-key":key,"timestamp":stamp,"signature":signature,"Content-Type":"application/json","Accept":"application/json"})


def prepare_protection(*,key,secret,timestamp,product_id,verified_product_id,position_size,kind,trigger,mark,tick,client_order_id):
    """Prepare a candidate protective request offline; venue schema not commissioned."""
    from decimal import Decimal
    if type(position_size) is not int or position_size==0 or kind not in ("stop","take_profit"):
        raise ValueError("invalid protection intent")
    trigger,mark,tick=map(lambda x:Decimal(str(x)),(trigger,mark,tick))
    if not all(x.is_finite() and x>0 for x in (trigger,mark,tick)) or trigger%tick:
        raise ValueError("invalid trigger or tick")
    direction=1 if position_size>0 else -1
    if direction*(trigger-mark)*(-1 if kind=="stop" else 1)<=0:
        raise ValueError("trigger on wrong side of mark")
    base=prepare_order(key=key,secret=secret,timestamp=timestamp,product_id=product_id,
        verified_product_id=verified_product_id,side="sell" if direction==1 else "buy",
        size=abs(position_size),client_order_id=client_order_id,reduce_only=True)
    payload=json.loads(base.data)
    payload.update(stop_order_type="stop_loss_order" if kind=="stop" else "take_profit_order",
                   stop_price=format(trigger,"f"),stop_trigger_method="mark_price")
    body=json.dumps(payload,separators=(",",":"),allow_nan=False)
    stamp=str(timestamp)
    signature=hmac.new(secret.encode(),("POST"+stamp+"/v2/orders"+body).encode(),hashlib.sha256).hexdigest()
    return Request(DEMO_HOST+"/v2/orders",data=body.encode(),method="POST",
        headers={"api-key":key,"timestamp":stamp,"signature":signature,"Content-Type":"application/json","Accept":"application/json"})


def prepare_amend(*,key,secret,timestamp,product_id,verified_product_id,order,owned_ids,position_size,trigger,mark,tick):
    """Offline amendment candidate. Never cancel existing protection."""
    from decimal import Decimal
    if type(order.get("id")) is not int or order["id"]<=0 or order.get("client_order_id") not in owned_ids:
        raise ValueError("unowned order")
    if order.get("product_id")!=product_id or order.get("reduce_only") is not True:
        raise ValueError("unexpected protective order")
    kind=order.get("kind")
    if type(position_size) is not int or not position_size or order.get("side")!=("sell" if position_size>0 else "buy"):
        raise ValueError("position mismatch")
    old,new=Decimal(str(order["trigger"])),Decimal(str(trigger))
    if not all(x.is_finite() and x>0 for x in (old,new)):
        raise ValueError("invalid trigger")
    if kind=="stop" and (new-old)*(1 if position_size>0 else -1)<0:
        raise ValueError("stop widening prohibited")
    prepare_protection(key=key,secret=secret,timestamp=timestamp,product_id=product_id,
        verified_product_id=verified_product_id,position_size=position_size,kind=kind,
        trigger=trigger,mark=mark,tick=tick,client_order_id=order["client_order_id"])
    body=json.dumps(dict(id=order["id"],product_id=product_id,stop_price=format(new,"f")),separators=(",",":"))
    stamp=str(timestamp)
    signature=hmac.new(secret.encode(),("PUT"+stamp+"/v2/orders"+body).encode(),hashlib.sha256).hexdigest()
    return Request(DEMO_HOST+"/v2/orders",data=body.encode(),method="PUT",
        headers={"api-key":key,"timestamp":stamp,"signature":signature,"Content-Type":"application/json","Accept":"application/json"})


def prepare_cancel(*,key,secret,timestamp,product_id,verified_product_id,order,owned_ids,position_size):
    """Offline cancellation candidate, restricted to a reconciled flat account."""
    if type(position_size) is not int or position_size!=0:
        raise ValueError("cancellation requires flat position")
    if type(product_id) is not int or product_id<=0 or product_id!=verified_product_id:
        raise ValueError("unverified product")
    if order.get("product_id")!=product_id or not order.get("client_order_id") or order["client_order_id"] not in owned_ids:
        raise ValueError("unowned order")
    if type(order.get("id")) is not int or order["id"]<=0:
        raise ValueError("invalid order id")
    if not key or not secret or type(timestamp) is not int or timestamp<=0:
        raise ValueError("invalid authentication inputs")
    body=json.dumps(dict(id=order["id"],product_id=product_id),separators=(",",":"))
    stamp=str(timestamp)
    signature=hmac.new(secret.encode(),("DELETE"+stamp+"/v2/orders"+body).encode(),hashlib.sha256).hexdigest()
    return Request(DEMO_HOST+"/v2/orders",data=body.encode(),method="DELETE",
        headers={"api-key":key,"timestamp":stamp,"signature":signature,"Content-Type":"application/json","Accept":"application/json"})
