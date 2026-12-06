"""Delta testnet order wire and persistent single-order commissioning journal.

No CLI submission. Live POST is callable only by a separately commissioned
caller supplying an exact, short-lived approval, not by the research scanner.
No production host, leverage changes, market orders or automatic retry.
"""
import argparse, hashlib, hmac, json, re, sqlite3, tempfile, time, unittest
from pathlib import Path
import urllib.request, urllib.error
import demo_broker as b
import exchange_reconcile as er
from order_transport import order_body, ack, canonical

PATH="/v2/orders"
def digest(account,symbol,body,max_premium,expires):
    return hashlib.sha256(canonical(dict(account=account,symbol=symbol,body=body,max_premium=str(max_premium),expires=expires)).encode()).hexdigest()

class Wire(er.Reader):
    def _request(self,method,path,payload=""):
        if method=="POST":
            if path!=PATH:raise b.BrokerError("write route prohibited")
        elif method=="GET":
            if payload or not re.fullmatch(r"/v2/orders/(?:[1-9]\d*|client_order_id/[A-Za-z0-9_-]{1,32})",path):raise b.BrokerError("read route prohibited")
        else:raise b.BrokerError("method prohibited")
        t=str(int(time.time()))
        sig=hmac.new(self._c["api_secret"].encode(),(method+t+path+payload).encode(),hashlib.sha256).hexdigest()
        req=urllib.request.Request(b.BASE+path,data=payload.encode() if method=="POST" else None,method=method,
             headers={"api-key":self._c["api_key"],"signature":sig,"timestamp":t,"User-Agent":"RecoverOptionsCommission/1.0","Accept":"application/json","Content-Type":"application/json"})
        try:
            with self._opener.open(req,timeout=12) as r:data=r.read(2000001)
            if len(data)>2000000:raise b.BrokerError("response exceeds bound")
            obj=json.loads(data)
            if not isinstance(obj,dict) or obj.get("success") is not True:raise b.BrokerError("exchange response unconfirmed")
            return obj
        except urllib.error.HTTPError as e:raise b.BrokerError("HTTP "+str(e.code)) from None
        except b.BrokerError:raise
        except Exception as e:raise b.BrokerError(type(e).__name__) from None
    def lookup_id(self,oid):
        if type(oid) is not int or oid<=0:raise b.BrokerError("invalid numeric id")
        obj=self._request("GET",PATH+"/"+str(oid))
        r=obj.get("result")
        if not isinstance(r,dict) or r.get("id")!=oid or str(r.get("user_id"))!=str(self._c["account_id"]):raise b.BrokerError("order identity mismatch")
        return obj
    def lookup_owned(self,cid,oid=None):
        if not re.fullmatch(r"ropt-[A-Za-z0-9_-]{1,27}",cid):raise b.BrokerError("invalid client order id")
        if oid is not None:
            obj=self.lookup_id(oid)
            if obj["result"].get("client_order_id")!=cid:raise b.BrokerError("client identity mismatch")
            return obj
        # A direct lookup can fail for terminal orders. Search bounded history;
        # zero results is NOT proof of non-submission.
        try:
            obj=self._request("GET",PATH+"/client_order_id/"+cid)
            r=obj.get("result")
            if not isinstance(r,dict) or r.get("client_order_id")!=cid or str(r.get("user_id"))!=str(self._c["account_id"]):raise b.BrokerError("client identity mismatch")
            return obj
        except b.BrokerError:pass
        rows=self.history("/v2/orders/history")
        matches={r["id"]:r for r in rows if r.get("client_order_id")==cid and str(r.get("user_id"))==str(self._c["account_id"]) and type(r.get("id")) is int}
        if len(matches)!=1:raise b.BrokerError("order remains unresolved")
        return self.lookup_id(next(iter(matches)))
    def historical_check(self):
        account=str(self._c["account_id"]);rows=self.history("/v2/orders/history")
        opts=[r for r in rows if er.SYMBOL.fullmatch(str(r.get("product_symbol",""))) and str(r.get("user_id"))==account and type(r.get("id")) is int]
        verified=0
        for r in opts[:3]:
            obj=self.lookup_id(r["id"]);z=obj["result"]
            if any(z.get(k)!=r.get(k) for k in ("product_id","size","unfilled_size","side","state")):raise b.BrokerError("history receipt mismatch")
            verified+=1
        return dict(account_suffix=account[-4:],history_orders=len(rows),options_orders=len(opts),numeric_lookup_verified=verified,execution_enabled=False)
    def _post(self,body):
        return self._request("POST",PATH,order_body(body))

class CommissionJournal:
    """Separate real-demo journal. No strategy selection or autonomous execution."""
    def __init__(self,path,account):
        if not re.fullmatch(r"\d*4574",str(account)):raise b.BrokerError("unexpected account")
        self.path=path;self.account=str(account)
        with self.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS identity(id INTEGER PRIMARY KEY CHECK(id=1),account TEXT NOT NULL,mode TEXT NOT NULL)")
            db.execute("INSERT OR IGNORE INTO identity VALUES(1,?,'demo_commission')",(self.account,))
            if db.execute("SELECT account,mode FROM identity WHERE id=1").fetchone()!=(self.account,"demo_commission"):raise b.BrokerError("journal identity mismatch")
            db.execute("CREATE TABLE IF NOT EXISTS commission(client_id TEXT PRIMARY KEY,body TEXT NOT NULL,symbol TEXT NOT NULL,approval TEXT UNIQUE NOT NULL,status TEXT NOT NULL,receipt TEXT,created INTEGER NOT NULL)")
    def connect(self):
        db=sqlite3.connect(self.path,timeout=5);db.execute("PRAGMA synchronous=FULL");return db
    def read(self,cid):
        with self.connect() as db:r=db.execute("SELECT body,symbol,status,receipt FROM commission WHERE client_id=?",(cid,)).fetchone()
        if not r:return None
        return dict(body=json.loads(r[0]),symbol=r[1],status=r[2],receipt=json.loads(r[3]) if r[3] else None,independent_fills_verified=False)
    def _store(self,cid,result):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            old=db.execute("SELECT receipt FROM commission WHERE client_id=?",(cid,)).fetchone()
            if not old:raise b.BrokerError("unknown request")
            if old[0]:
                prev=json.loads(old[0])
                if prev["order_id"]!=result["order_id"] or result["reported_filled"]<prev["reported_filled"] or (prev["terminal"] and prev!=result):raise b.BrokerError("receipt conflict")
            db.execute("UPDATE commission SET status=?,receipt=? WHERE client_id=?",("terminal_observed" if result["terminal"] else "acknowledged",canonical(result),cid))
    def submit_one(self,wire,symbol,body,max_premium,expires,approved_digest):
        """Only one-lot long premium commissioning from a flat account.
        Explicit approval must be obtained by the caller for this exact digest.
        Digest is a binding, not an authentication or owner approval system.
        No caller in this module invokes this method against the real exchange.
        """
        if type(wire) is not Wire or str(wire._c["account_id"])!=self.account:raise b.BrokerError("wire account mismatch")
        encoded=order_body(body);cid=body["client_order_id"]
        if body["side"]!="buy" or body["size"]!=1 or body["reduce_only"]:raise b.BrokerError("commissioning buy only")
        now=int(time.time())
        if type(expires) is not int or not now<expires<=now+300:raise b.BrokerError("approval expired or invalid")
        ceiling=b.number(max_premium)
        expected=digest(self.account,symbol,body,max_premium,expires)
        if not isinstance(approved_digest,str) or not hmac.compare_digest(expected,approved_digest):raise b.BrokerError("approval binding mismatch")
        old=self.read(cid)
        if old:
            if old["body"]!=body or old["symbol"]!=symbol:raise b.BrokerError("conflicting order")
            return old
        product=wire.product(symbol)
        check=b.preview(product,symbol,"buy",1,body["limit_price"],cid)
        if check["body"]!=body:raise b.BrokerError("product binding mismatch")
        cost=b.number(product["contract_value"])*b.number(body["limit_price"])
        if ceiling<=0 or cost>ceiling:raise b.BrokerError("premium ceiling exceeded")
        snap=wire.snapshot()
        if not snap["flat"] or not snap["account_verified"] or b.number(snap["available_usd"])<cost:raise b.BrokerError("account preflight failed")
        if int(time.time())>=expires:raise b.BrokerError("approval expired during preflight")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            # One commissioning opening order in this journal, including uncertain attempts.
            if db.execute("SELECT count(*) FROM commission").fetchone()[0]:raise b.BrokerError("commissioning request already recorded")
            db.execute("INSERT INTO commission VALUES(?,?,?,?,'uncertain',NULL,?)",(cid,encoded,symbol,expected,int(time.time())))
        try:self._store(cid,ack(wire._post(body),body,self.account))
        except (b.BrokerError,ValueError,KeyError,TypeError):pass
        return self.read(cid)
    def recover(self,wire,cid):
        if type(wire) is not Wire or str(wire._c["account_id"])!=self.account:raise b.BrokerError("wire account mismatch")
        r=self.read(cid)
        if not r:raise b.BrokerError("unknown request")
        try:
            obj=wire.lookup_owned(cid,r["receipt"]["order_id"] if r["receipt"] else None)
            self._store(cid,ack(obj,r["body"],self.account))
        except (b.BrokerError,ValueError,KeyError,TypeError):pass
        return self.read(cid)

class Tests(unittest.TestCase):
    def setUp(self):
        self.d=tempfile.TemporaryDirectory();self.addCleanup(self.d.cleanup)
        self.w=Wire(dict(environment="delta-india-demo",account_id="1234574",api_key="fake",api_secret="fake"))
        self.j=CommissionJournal(Path(self.d.name)/"c.sqlite","1234574")
        self.s="C-BTC-60000-311229"
        self.p=dict(symbol=self.s,id=1,contract_type="call_options",state="live",trading_status="operational",contract_value=".001",tick_size=".5",settlement_time="2029-12-31T12:00:00Z")
        self.body=b.preview(self.p,self.s,"buy",1,"10.5","ropt-test")["body"]
        self.w.product=lambda s:self.p
        self.w.snapshot=lambda:dict(flat=True,account_verified=True,available_usd="739.29")
        self.calls=0
        self.w._post=self.mock_post
        self.exp=int(time.time())+120
    def mock_post(self,body):
        self.calls+=1
        return dict(success=True,result=dict(id=10,user_id=1234574,product_id=1,side="buy",size=1,client_order_id=body["client_order_id"],state="closed",unfilled_size=0,average_fill_price="10.5"))
    def submit(self,body=None,ceiling="1",approval=None):
        body=self.body if body is None else body
        return self.j.submit_one(self.w,self.s,body,ceiling,self.exp,approval if approval is not None else digest("1234574",self.s,body,ceiling,self.exp))
    def test_approval(self):
        with self.assertRaises(b.BrokerError):self.submit(approval="wrong")
        self.assertEqual(self.calls,0)
    def test_ceiling(self):
        with self.assertRaises(b.BrokerError):self.submit(ceiling=".001")
    def test_once(self):
        self.assertEqual(self.submit()["status"],"terminal_observed")
        self.assertEqual(self.submit()["status"],"terminal_observed");self.assertEqual(self.calls,1)
    def test_uncertain(self):
        def fail(body):raise b.BrokerError("timeout")
        self.w._post=fail;self.assertEqual(self.submit()["status"],"uncertain")
        self.j=CommissionJournal(self.j.path,"1234574");self.w._post=self.mock_post
        self.assertEqual(self.submit()["status"],"uncertain");self.assertEqual(self.calls,0)
        self.w.lookup_owned=lambda *a:self.mock_post(self.body)
        self.assertEqual(self.j.recover(self.w,"ropt-test")["status"],"terminal_observed")
    def test_flat(self):
        self.w.snapshot=lambda:dict(flat=False,account_verified=True,available_usd="739")
        with self.assertRaises(b.BrokerError):self.submit()
    def test_short(self):
        with self.assertRaises(b.BrokerError):self.submit(body=dict(self.body,side="sell"))
    def test_numeric(self):
        self.w._request=lambda *a:self.mock_post(self.body)
        self.assertEqual(self.w.lookup_id(10)["result"]["id"],10)
        with self.assertRaises(b.BrokerError):self.w.lookup_id(11)
    def test_history_fallback(self):
        self.w._request=lambda *a:(_ for _ in ()).throw(b.BrokerError("not found"))
        x=self.mock_post(self.body);self.w.history=lambda p:[x["result"]];self.w.lookup_id=lambda i:x
        self.assertEqual(self.w.lookup_owned("ropt-test")["result"]["id"],10)
    def test_history_unknown(self):
        self.w._request=lambda *a:(_ for _ in ()).throw(b.BrokerError("not found"))
        self.w.history=lambda p:[]
        with self.assertRaises(b.BrokerError):self.w.lookup_owned("ropt-test")
    def test_forbidden_route(self):
        with self.assertRaises(b.BrokerError):self.w._request("POST","/v2/wallet/transfer","{}")

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");p.add_argument("--check",action="store_true");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not a.check:p.error("read-only check or offline tests only")
    try:print(json.dumps(Wire(b.credentials()).historical_check()))
    except b.BrokerError as e:print(json.dumps({"error":str(e),"execution_enabled":False}));raise SystemExit(1)
    except Exception as e:print(json.dumps({"error":type(e).__name__,"execution_enabled":False}));raise SystemExit(1)
