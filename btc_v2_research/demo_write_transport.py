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
