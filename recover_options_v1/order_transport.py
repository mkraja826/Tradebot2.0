"""Demo order transport protocol and durable ambiguous-response journal.

Mock transport only. No live POST, no production endpoints, no broker
credentials read. Acknowledged quantities are not independently verified fills.
"""
import argparse, hashlib, hmac, json, re, sqlite3, tempfile, time, unittest
from pathlib import Path
from decimal import Decimal
from demo_broker import BASE, BrokerError, number

PATH="/v2/orders"
TERMINAL={"closed","cancelled"}
FIELDS={"product_id","side","size","limit_price","client_order_id","order_type","time_in_force","reduce_only"}

def canonical(obj):
    return json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False)

def order_body(body):
    if not isinstance(body,dict) or set(body)!=FIELDS:raise BrokerError("unexpected order fields")
    if type(body["product_id"]) is not int or body["product_id"]<=0:raise BrokerError("invalid product id")
    if type(body["size"]) is not int or not 1<=body["size"]<=100:raise BrokerError("invalid size")
    if body["side"] not in ("buy","sell") or body["order_type"]!="limit_order" or body["time_in_force"]!="ioc":raise BrokerError("limit IOC only")
    if type(body["reduce_only"]) is not bool:raise BrokerError("invalid reduce only")
    if not isinstance(body["limit_price"],str) or number(body["limit_price"])<=0:raise BrokerError("invalid limit price")
    if not isinstance(body["client_order_id"],str) or not re.fullmatch(r"ropt-[A-Za-z0-9_-]{1,27}",body["client_order_id"]):raise BrokerError("invalid client id")
    return canonical(body)

def sign(secret,method,timestamp,path,body=""):
    if method=="POST" and path!=PATH:raise BrokerError("route not allowed")
    if method=="GET" and not re.fullmatch(r"/v2/orders/client_order_id/ropt-[A-Za-z0-9_-]{1,27}",path):raise BrokerError("route not allowed")
    if method not in ("GET","POST") or (method=="GET" and body):raise BrokerError("invalid method or body")
    return hmac.new(secret.encode(),(method+timestamp+path+body).encode(),hashlib.sha256).hexdigest()

def ack(response,body,account):
    if not isinstance(response,dict) or response.get("success") is not True or not isinstance(response.get("result"),dict):raise BrokerError("unconfirmed response")
    r=response["result"]
    for key in ("client_order_id","product_id","side","size"):
        if r.get(key)!=body[key]:raise BrokerError("receipt identity mismatch")
    if str(r.get("user_id"))!=account:raise BrokerError("receipt account mismatch")
    if type(r.get("id")) is not int or r["id"]<=0:raise BrokerError("invalid order id")
    if r.get("state") not in ("open","pending","closed","cancelled"):raise BrokerError("unknown order status")
    n=r.get("unfilled_size")
    if type(n) is not int or not 0<=n<=body["size"]:raise BrokerError("invalid unfilled size")
    filled=body["size"]-n
    avg=r.get("average_fill_price")
    if filled and (avg is None or number(avg)<=0):raise BrokerError("missing fill price")
    if filled and ((body["side"]=="buy" and number(avg)>number(body["limit_price"])) or (body["side"]=="sell" and number(avg)<number(body["limit_price"]))):raise BrokerError("fill price outside limit")
    return dict(order_id=r["id"],state=r["state"],reported_filled=filled,unfilled=n,
                average_fill_price=str(number(avg)) if filled else None,
                terminal=r["state"] in TERMINAL,independent_fills_verified=False)

class MockTransport:
    """Local fixture only. Does not perform any network I/O."""
    def __init__(self,account="1234574",mode="partial"):
        self.account=account;self.mode=mode;self.orders={};self.post_count=0
    def post(self,body):
        self.post_count+=1
        if self.mode=="reject":return {"success":False,"error":{"code":"simulated_rejection"}}
        n=0 if self.mode=="full" else body["size"]-1
        r=dict(id=self.post_count,user_id=self.account,client_order_id=body["client_order_id"],
               product_id=body["product_id"],side=body["side"],size=body["size"],unfilled_size=n,
               average_fill_price=body["limit_price"],state="closed" if not n else "cancelled")
        self.orders[body["client_order_id"]]={"success":True,"result":r}
        if self.mode=="timeout":raise TimeoutError("mock ambiguous response")
        return self.orders[body["client_order_id"]]
    def lookup(self,client_id):
        return self.orders.get(client_id,{"success":False})

class Journal:
    def __init__(self,path,account):
        if not isinstance(account,str) or not re.fullmatch(r"\d*4574",account):raise BrokerError("wrong demo account")
        self.path=path;self.account=account
        with self.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS identity(id INTEGER PRIMARY KEY CHECK(id=1),account TEXT NOT NULL,mode TEXT NOT NULL)")
            db.execute("INSERT OR IGNORE INTO identity VALUES(1,?,'mock')",(account,))
            if db.execute("SELECT account,mode FROM identity WHERE id=1").fetchone()!=(account,"mock"):raise BrokerError("journal identity mismatch")
            db.execute("CREATE TABLE IF NOT EXISTS requests(client_id TEXT PRIMARY KEY,body TEXT NOT NULL,status TEXT NOT NULL,receipt TEXT,created INTEGER NOT NULL)")
    def connect(self):
        db=sqlite3.connect(self.path,timeout=5)
        db.execute("PRAGMA synchronous=FULL")
        return db
    def get(self,client_id):
        with self.connect() as db:
            row=db.execute("SELECT body,status,receipt FROM requests WHERE client_id=?",(client_id,)).fetchone()
        if not row:return None
        return dict(body=json.loads(row[0]),status=row[1],receipt=json.loads(row[2]) if row[2] else None,
                    execution_enabled=False,synthetic=True)
    def submit(self,body,transport):
        if type(transport) is not MockTransport or transport.account!=self.account:raise BrokerError("mock transport only")
        encoded=order_body(body);cid=body["client_order_id"]
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            old=db.execute("SELECT body FROM requests WHERE client_id=?",(cid,)).fetchone()
            if old:
                if old[0]!=encoded:raise BrokerError("client id reused with different order")
                return self.get(cid)
            if db.execute("SELECT count(*) FROM requests WHERE status!='terminal_observed'").fetchone()[0]:
                raise BrokerError("previous request unresolved")
            if db.execute("SELECT count(*) FROM requests").fetchone()[0]>=10000:raise BrokerError("journal capacity")
            # Durable ambiguous state BEFORE invoking transport. A crash here
            # must never cause an automatic resend.
            db.execute("INSERT INTO requests VALUES(?,?,'uncertain',NULL,?)",(cid,encoded,int(time.time())))
        try:
            response=transport.post(body)
            self.store(cid,ack(response,body,self.account))
        except (TimeoutError,BrokerError,ValueError,KeyError,TypeError):
            pass
        return self.get(cid)
    def store(self,cid,receipt):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            old=db.execute("SELECT status,receipt FROM requests WHERE client_id=?",(cid,)).fetchone()
            if not old:raise BrokerError("unregistered request")
            if old[1]:
                prev=json.loads(old[1])
                if prev["order_id"]!=receipt["order_id"] or receipt["reported_filled"]<prev["reported_filled"]:raise BrokerError("receipt regression")
                if prev["terminal"] and prev!=receipt:raise BrokerError("terminal receipt changed")
            db.execute("UPDATE requests SET status=?,receipt=? WHERE client_id=?",
                       ("terminal_observed" if receipt["terminal"] else "acknowledged",canonical(receipt),cid))
    def recover(self,cid,transport):
        if type(transport) is not MockTransport or transport.account!=self.account:raise BrokerError("mock transport only")
        old=self.get(cid)
        if old is None:raise BrokerError("unknown request")
        if old["status"]=="terminal_observed":return old
        try:self.store(cid,ack(transport.lookup(cid),old["body"],self.account))
        except (TimeoutError,BrokerError,ValueError,KeyError,TypeError):pass
        return self.get(cid)

class Tests(unittest.TestCase):
    def setUp(self):
        self.d=tempfile.TemporaryDirectory();self.addCleanup(self.d.cleanup)
        self.p=Path(self.d.name)/"requests.sqlite";self.j=Journal(self.p,"1234574")
        self.b=dict(product_id=1,side="buy",size=2,limit_price="10.5",client_order_id="ropt-test",order_type="limit_order",time_in_force="ioc",reduce_only=False)
    def test_signature(self):
        self.assertEqual(sign("test","POST","123",PATH,'{}'),hmac.new(b"test",b"POST123/v2/orders{}",hashlib.sha256).hexdigest())
    def test_partial(self):
        r=self.j.submit(self.b,MockTransport());self.assertEqual(r["receipt"]["reported_filled"],1);self.assertFalse(r["receipt"]["independent_fills_verified"])
    def test_timeout_recovery(self):
        t=MockTransport(mode="timeout");self.assertEqual(self.j.submit(self.b,t)["status"],"uncertain")
        j=Journal(self.p,"1234574");self.assertEqual(j.submit(self.b,t)["status"],"uncertain");self.assertEqual(t.post_count,1)
        self.assertEqual(j.recover("ropt-test",t)["status"],"terminal_observed");self.assertEqual(t.post_count,1)
    def test_no_lookup(self):
        t=MockTransport(mode="reject");self.j.submit(self.b,t);self.assertEqual(self.j.recover("ropt-test",t)["status"],"uncertain")
    def test_block_second(self):
        t=MockTransport(mode="reject");self.j.submit(self.b,t)
        with self.assertRaises(BrokerError):self.j.submit(dict(self.b,client_order_id="ropt-next"),t)
    def test_conflict(self):
        t=MockTransport();self.j.submit(self.b,t)
        with self.assertRaises(BrokerError):self.j.submit(dict(self.b,size=3),t)
    def test_account_mismatch(self):
        with self.assertRaises(BrokerError):self.j.submit(self.b,MockTransport(account="4564574"))
    def test_journal_account(self):
        with self.assertRaises(BrokerError):Journal(self.p,"9994574")
    def test_no_real_transport(self):
        with self.assertRaises(BrokerError):self.j.submit(self.b,object())
    def test_wrong_order_type(self):
        with self.assertRaises(BrokerError):order_body(dict(self.b,order_type="market_order"))
    def test_wrong_receipt(self):
        t=MockTransport();r=t.post(self.b);r["result"]["product_id"]=2
        with self.assertRaises(BrokerError):ack(r,self.b,t.account)
    def test_bad_price(self):
        t=MockTransport();r=t.post(self.b);r["result"]["average_fill_price"]="11"
        with self.assertRaises(BrokerError):ack(r,self.b,t.account)
    def test_terminal_regression(self):
        t=MockTransport();r=self.j.submit(self.b,t)["receipt"]
        with self.assertRaises(BrokerError):self.j.store("ropt-test",dict(r,reported_filled=0))
    def test_full(self):
        r=self.j.submit(self.b,MockTransport(mode="full"));self.assertEqual(r["receipt"]["reported_filled"],2)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    p.error("mock protocol only; no order transmission")
