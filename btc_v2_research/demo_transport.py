"""Read-only authenticated transport for isolated demo commissioning."""
import hashlib,hmac,json,time
from urllib.parse import urlencode
from urllib.request import Request,build_opener,HTTPRedirectHandler
from btc_v2_research.demo_execution_contract import DEMO_HOST

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

class DemoTransport:
    PATHS=frozenset(("/v2/profile","/v2/wallet/balances","/v2/positions","/v2/orders","/v2/products"))
    def __init__(self,key,secret,endpoint=DEMO_HOST,clock=time.time,opener=None):
        if endpoint!=DEMO_HOST or not key or not secret:
            raise ValueError("explicit demo credentials required")
        self._key,self._secret=key,secret.encode()
        self._clock=clock
        self._opener=opener or build_opener(NoRedirect())
    def get(self,path,params=None,*,envelope=False):
        if path not in self.PATHS:
            raise ValueError("unapproved read path")
        query=("?"+urlencode(params)) if params else ""
        stamp=str(int(self._clock()))
        signature=hmac.new(self._secret,("GET"+stamp+path+query).encode(),hashlib.sha256).hexdigest()
        request=Request(DEMO_HOST+path+query,headers={"api-key":self._key,"timestamp":stamp,"signature":signature,"Accept":"application/json","User-Agent":"recover-btc-demo"},method="GET")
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
