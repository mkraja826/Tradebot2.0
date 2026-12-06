"""Read-only authenticated transport for isolated demo commissioning."""
import hashlib,hmac,json,time,re
from urllib.parse import urlencode
from urllib.request import Request,build_opener,HTTPRedirectHandler
from btc_v2_research.demo_execution_contract import DEMO_HOST

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

class DemoTransport:
    PATHS=frozenset(("/v2/profile","/v2/wallet/balances","/v2/positions","/v2/orders","/v2/products",
                    "/v2/positions/margined","/v2/products/BTCUSD",
                    "/v2/products/84/orders/leverage","/v2/tickers/BTCUSD",
                    "/v2/fills","/v2/orders/history","/v2/wallet/transactions"))
    def __init__(self,key,secret,endpoint=DEMO_HOST,clock=time.time,opener=None):
        if endpoint!=DEMO_HOST or not key or not secret:
            raise ValueError("explicit demo credentials required")
        self._key,self._secret=key,secret.encode()
        self._clock=clock
        self._opener=opener or build_opener(NoRedirect())
    def get(self,path,params=None,*,envelope=False):
        if path in ("/v2/fills","/v2/orders/history"):
            p=params or {}
            if (p.get("product_ids")!="84" or not {"start_time","end_time"}.issubset(p)
                    or set(p)-{"product_ids","start_time","end_time","page_size","after"}
                    or any(type(p[k]) is not int for k in ("start_time","end_time"))
                    or not 0<p["start_time"]<=p["end_time"]):
                raise ValueError("bounded_btc_history_scope_required")
        if path == "/v2/wallet/transactions":
            p=params or {}
            if (not {"asset_ids","start_time","end_time"}.issubset(p)
                    or set(p)-{"asset_ids","start_time","end_time","page_size","after"}
                    or not re.fullmatch(r"[1-9][0-9]{0,19}",str(p["asset_ids"]))
                    or any(type(p[k]) is not int for k in ("start_time","end_time"))
                    or not 0<p["start_time"]<=p["end_time"]
                    or p["end_time"]-p["start_time"]>86_400_000_000):
                raise ValueError("bounded_wallet_history_scope_required")
        if path not in self.PATHS and not re.fullmatch(
                r"/v2/orders/(?:[1-9][0-9]{0,19}|client_order_id/rv3[0-9a-f]{24})", path):
            raise ValueError("unapproved read path")
        query=("?"+urlencode(params)) if params else ""
        stamp=str(int(self._clock()))
        signature=hmac.new(self._secret,("GET"+stamp+path+query).encode(),hashlib.sha256).hexdigest()
        request=Request(DEMO_HOST+path+query,headers={"api-key":self._key,"timestamp":stamp,"signature":signature,"Accept":"application/json","User-Agent":"recover-btc-demo","Cache-Control":"no-cache, no-store"},method="GET")
        with self._opener.open(request,timeout=10) as response:
            raw=response.read(2*1024*1024+1)
        if len(raw)>2*1024*1024:
            raise ValueError("response exceeds limit")
        data=json.loads(raw)
        if not isinstance(data,dict) or data.get("success") is not True or "result" not in data:
            raise ValueError("demo API response rejected")
        if envelope:
            return data
        if (data.get("meta") or {}).get("after"):
            raise ValueError("incomplete paginated snapshot")
        return data["result"]

    def pages(self,path,params=None,*,max_pages=40):
        if path not in ("/v2/products","/v2/orders","/v2/fills","/v2/orders/history","/v2/wallet/transactions"):
            raise ValueError("unsupported pagination path")
        query=dict(params or {})
        if "after" in query or "before" in query or not 1<=max_pages<=40:
            raise ValueError("invalid pagination configuration")
        query["page_size"]=50 if path in ("/v2/fills","/v2/orders/history","/v2/wallet/transactions") else 100
        seen=set()
        rows=[]
        for _ in range(max_pages):
            page=self.get(path,query,envelope=True)
            if not isinstance(page["result"],list) or not isinstance(page.get("meta"),dict) or "after" not in page["meta"]:
                raise ValueError("invalid pagination envelope")
            rows.extend(page["result"])
            cursor=page["meta"]["after"]
            if cursor is None:
                return rows
            if not isinstance(cursor,str) or not cursor or cursor in seen:
                raise ValueError("invalid or repeated cursor")
            seen.add(cursor)
            query["after"]=cursor
        raise ValueError("pagination limit exceeded")
