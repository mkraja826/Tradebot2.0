"""Account-bound Delta India demo preflight and non-transmitting order preview."""
import argparse, datetime, decimal, hashlib, hmac, json, os, pathlib, re, stat, time, unittest
import urllib.request, urllib.error, urllib.parse
from types import MappingProxyType

BASE="https://cdn-ind.testnet.deltaex.org"
CREDENTIAL_PATH="/etc/recover-options-main/credentials.json"
ALLOWED=MappingProxyType({"/v2/wallet/balances":("",),"/v2/positions/margined":("",),
         "/v2/orders":("?state=open&page_size=100","?state=pending&page_size=100"),
         "/v2/users/trading_preferences":("",), "/v2/sub_accounts":("",)})
class BrokerError(Exception):pass
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kw):return None

def credentials(path=CREDENTIAL_PATH):
    p=pathlib.Path(path)
    d=p.parent.lstat()
    if not stat.S_ISDIR(d.st_mode) or d.st_uid!=0 or stat.S_IMODE(d.st_mode)!=0o700:raise BrokerError("unsafe credential directory")
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or stat.S_IMODE(s.st_mode)!=0o600 or s.st_size>16384:raise BrokerError("unsafe credential file")
        c=json.load(f)
    if c.get("environment")!="delta-india-demo" or not re.fullmatch(r"\d+4574|4574",str(c.get("account_id",""))):raise BrokerError("unexpected account or environment")
    if not all(isinstance(c.get(k),str) and c[k] for k in ("api_key","api_secret")):raise BrokerError("missing credentials")
    return c

def signature(secret,timestamp,path,query=""):
    return hmac.new(secret.encode(),("GET"+timestamp+path+query).encode(),hashlib.sha256).hexdigest()

def number(x):
    try:
        if isinstance(x,bool):raise ValueError()
        d=decimal.Decimal(str(x))
        if not d.is_finite() or abs(d)>decimal.Decimal("1e15"):raise ValueError()
        return d
    except (ValueError,decimal.InvalidOperation,TypeError):raise BrokerError("invalid numeric value") from None

class DemoReadOnly:
    def __init__(self,c):
        if c.get("environment")!="delta-india-demo" or not str(c.get("account_id","")).endswith("4574"):raise BrokerError("unexpected account")
        self._c=c
        self._opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    def private_allowed(self,path,query):
        return query in ALLOWED.get(path,())
    def get(self,path,query="",private=True):
        if private:
            if not self.private_allowed(path,query):raise BrokerError("private endpoint not allowed")
        elif not re.fullmatch(r"/v2/products/[CP]-(BTC|ETH)-\d+(?:\.\d+)?-\d{6}",path) or query:
            raise BrokerError("public endpoint not allowed")
        headers={"Accept":"application/json","User-Agent":"RecoverOptionsReadOnly/1.0"}
        if private:
            t=str(int(time.time()))
            headers.update({"api-key":self._c["api_key"],"timestamp":t,"signature":signature(self._c["api_secret"],t,path,query)})
        try:
            req=urllib.request.Request(BASE+path+query,headers=headers,method="GET")
            with self._opener.open(req,timeout=12) as r:data=r.read(2000001)
            if len(data)>2000000:raise BrokerError("response too large")
            obj=json.loads(data)
            if not isinstance(obj,dict) or obj.get("success") is not True:raise BrokerError("exchange rejected read")
            return obj
        except urllib.error.HTTPError as e:raise BrokerError("HTTP "+str(e.code)) from None
        except BrokerError:raise
        except Exception as e:raise BrokerError(type(e).__name__) from None
    def snapshot(self):
        wallet=self.get("/v2/wallet/balances")
        rows=wallet.get("result")
        if not isinstance(rows,list) or not rows or any(not isinstance(r,dict) or "user_id" not in r for r in rows):raise BrokerError("wallet schema mismatch")
        if {str(r["user_id"]) for r in rows}!={str(self._c["account_id"])}:raise BrokerError("account identity mismatch")
        usd=[r for r in rows if r.get("asset_symbol")=="USD"]
        if len(usd)!=1:raise BrokerError("USD wallet missing or ambiguous")
        balance=number(usd[0]["available_balance"])
        if balance<0:raise BrokerError("negative available balance")
        counts={}
        for name,path,q in (("positions","/v2/positions/margined",""),("open_orders","/v2/orders","?state=open&page_size=100"),("pending_orders","/v2/orders","?state=pending&page_size=100")):
            obj=self.get(path,q);rs=obj.get("result")
            if not isinstance(rs,list) or (obj.get("meta") or {}).get("after"):raise BrokerError("incomplete account read")
            for r in rs:
                if not isinstance(r,dict) or ("user_id" in r and str(r["user_id"])!=str(self._c["account_id"])):raise BrokerError("account mismatch in position/order")
            counts[name]=sum(number(r["size"])!=0 for r in rs) if name=="positions" else len(rs)
        return dict(environment="delta-india-demo",account_suffix="4574",account_verified=True,
            available_usd=str(balance),**counts,flat=not any(counts.values()),
            trading_permission_verified=False,execution_enabled=False,observed_at=int(time.time()))
    def product(self,symbol):
        return self.get("/v2/products/"+symbol,private=False).get("result")

def preview(product,symbol,side,size,price,client_id,reduce_only=False,now=None):
    # Schema preview only: does not check portfolio coverage, margin or order permission.
    m=re.fullmatch(r"([CP])-(BTC|ETH)-(\d+(?:\.\d+)?)-(\d{6})",symbol)
    if not m or not isinstance(product,dict) or product.get("symbol")!=symbol:raise BrokerError("invalid option product")
    if product.get("contract_type")!=("call_options" if m[1]=="C" else "put_options"):raise BrokerError("option type mismatch")
    if product.get("state")!="live" or product.get("trading_status")!="operational":raise BrokerError("product not operational")
    if type(product.get("id")) is not int or product["id"]<=0:raise BrokerError("invalid product id")
    if number(product.get("contract_value"))<=0:raise BrokerError("invalid multiplier")
    try:expiry=datetime.datetime.fromisoformat(str(product["settlement_time"]).replace("Z","+00:00"))
    except (KeyError,ValueError):raise BrokerError("invalid settlement timestamp") from None
    if expiry.tzinfo is None or expiry.timestamp()<=(time.time() if now is None else now):raise BrokerError("expired contract")
    if side not in ("buy","sell") or type(size) is not int or not 1<=size<=100 or type(reduce_only) is not bool:raise BrokerError("invalid order")
    if not isinstance(client_id,str) or not re.fullmatch(r"ropt-[A-Za-z0-9_-]{1,27}",client_id):raise BrokerError("invalid client id")
    tick=number(product.get("tick_size"));p=number(price)
    if tick<=0 or p<=0 or p%tick!=0:raise BrokerError("invalid tick-aligned limit")
    return dict(transmission_enabled=False,portfolio_risk_verified=False,body=dict(product_id=product["id"],side=side,size=size,
        limit_price=format(p,"f"),client_order_id=client_id,order_type="limit_order",time_in_force="ioc",reduce_only=reduce_only))

class Tests(unittest.TestCase):
    def product(self):
        return dict(symbol="C-BTC-60000-071226",contract_type="call_options",state="live",trading_status="operational",
                    id=1,contract_value=".001",tick_size=".5",settlement_time="2026-12-07T12:00:00Z")
    def call(self,**kw):
        args=dict(product=self.product(),symbol="C-BTC-60000-071226",side="buy",size=1,price="10.5",client_id="ropt-test",now=1700000000)
        args.update(kw);return preview(**args)
    def test_preview(self):
        self.assertFalse(self.call()["transmission_enabled"]);self.assertEqual(self.call()["body"]["time_in_force"],"ioc")
    def test_tick(self):
        with self.assertRaises(BrokerError):self.call(price="10.1")
    def test_expiry(self):
        with self.assertRaises(BrokerError):self.call(now=1900000000)
    def test_invalid_size(self):
        for n in (0,True,101):
            with self.assertRaises(BrokerError):self.call(size=n)
    def test_wrong_symbol(self):
        with self.assertRaises(BrokerError):self.call(symbol="BTCUSD")
    def test_invalid_id(self):
        with self.assertRaises(BrokerError):self.call(client_id="other")
    def test_inactive(self):
        with self.assertRaises(BrokerError):self.call(product=dict(self.product(),state="expired"))
    def test_read_allowlist(self):
        b=DemoReadOnly(dict(environment="delta-india-demo",account_id="1234574"))
        with self.assertRaises(BrokerError):b.get("/v2/orders","")
    def test_policy_immutable(self):
        with self.assertRaises(TypeError):ALLOWED["/v2/orders"]=("",)
    def test_preferences_policy(self):
        b=DemoReadOnly(dict(environment="delta-india-demo",account_id="1234574"))
        self.assertTrue(b.private_allowed("/v2/users/trading_preferences",""))
        self.assertFalse(b.private_allowed("/v2/users/trading_preferences","?user_id=2"))
        self.assertFalse(b.private_allowed("/v2/fills","?page_size=50"))
    def test_account(self):
        with self.assertRaises(BrokerError):DemoReadOnly(dict(environment="production",account_id="1234574"))
    def test_identity_mismatch(self):
        b=DemoReadOnly(dict(environment="delta-india-demo",account_id="1234574"))
        b.get=lambda *a,**k:{"result":[{"user_id":9}]}
        with self.assertRaises(BrokerError):b.snapshot()
    def test_snapshot(self):
        b=DemoReadOnly(dict(environment="delta-india-demo",account_id="1234574"))
        b.get=lambda p,*a,**k:{"result":[{"user_id":1234574,"asset_symbol":"USD","available_balance":"739.29"}] if "wallet" in p else []}
        self.assertTrue(b.snapshot()["flat"])
    def test_incomplete(self):
        b=DemoReadOnly(dict(environment="delta-india-demo",account_id="1234574"))
        b.get=lambda p,*a,**k:{"result":[{"user_id":1234574,"asset_symbol":"USD","available_balance":"739.29"}]} if "wallet" in p else {"result":[],"meta":{"after":"next"}}
        with self.assertRaises(BrokerError):b.snapshot()

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");p.add_argument("--check",action="store_true");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not a.check:p.error("choose --check or --self-test")
    try:print(json.dumps(DemoReadOnly(credentials()).snapshot(),allow_nan=False))
    except BrokerError as e:print(json.dumps({"error":str(e),"execution_enabled":False}));raise SystemExit(1)
    except Exception as e:print(json.dumps({"error":type(e).__name__,"execution_enabled":False}));raise SystemExit(1)
