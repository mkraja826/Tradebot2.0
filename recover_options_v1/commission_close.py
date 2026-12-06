"""Single-contract commissioning close and independent fill verification.

No CLI writes to exchange. Caller must independently obtain explicit approval
of the exact close intent. Test fixtures never use real credentials.
"""
import argparse, hashlib, hmac, json, re, sqlite3, tempfile, time, unittest
from pathlib import Path
import demo_broker as b
import exchange_reconcile as er
from demo_wire import Wire, CommissionJournal, digest
from order_transport import ack, canonical, order_body

def fill_proof(receipt,body,symbol,fills,account):
    if not receipt or receipt.get("terminal") is not True:raise b.BrokerError("terminal acknowledgement required")
    matches=[f for f in fills.values() if f["order_id"]==str(receipt["order_id"])]
    if len({f["id"] for f in matches})!=len(matches):raise b.BrokerError("duplicate independent fill identity")
    qty=0;total=b.number(0);fees=b.number(0)
    for f in matches:
        if f["product_id"]!=str(body["product_id"]) or f["symbol"]!=symbol or f["side"]!=body["side"] or f["type"]!="normal" or f["settling_asset"]!="USD":
            raise b.BrokerError("unexpected fill identity or economics")
        q=f["size"];price=b.number(f["price"])
        if type(q) is not int or q<=0 or price<=0:raise b.BrokerError("invalid fill")
        limit=b.number(body["limit_price"])
        if (body["side"]=="buy" and price>limit) or (body["side"]=="sell" and price<limit):raise b.BrokerError("fill outside limit")
        qty+=q;total+=q*price;fees+=b.number(f["commission"])
    if qty!=receipt["reported_filled"]:raise b.BrokerError("independent quantity mismatch")
    if qty and abs(total/qty-b.number(receipt["average_fill_price"]))>b.number("0.00000001"):raise b.BrokerError("average fill price mismatch")
    return dict(account_suffix=account[-4:],order_id=receipt["order_id"],quantity=qty,price_total=str(total),commission_usd=str(fees),fill_ids=sorted(f["id"] for f in matches),verified=True)

def opening_record(j):
    with j.connect() as db:
        rows=db.execute("SELECT client_id FROM commission").fetchall()
    if len(rows)!=1:raise b.BrokerError("exactly one opening request required")
    return j.read(rows[0][0])

def check_open(j,wire):
    if type(wire) is not Wire or str(wire._c["account_id"])!=j.account:raise b.BrokerError("account mismatch")
    r=opening_record(j);s=wire.capture()
    if s["account"]!=j.account:raise b.BrokerError("account mismatch")
    proof=fill_proof(r["receipt"],r["body"],r["symbol"],s["fills"],j.account)
    qty=proof["quantity"]
    expected={str(r["body"]["product_id"]):qty} if qty else {}
    if qty not in (0,1) or s["positions"]!=expected or s["open_count"]:raise b.BrokerError("opening position or orders mismatch")
    return r,proof,s

class CloseJournal:
    def __init__(self,path,opening):
        self.path=path;self.opening=opening;self.account=opening.account
        with self.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS identity(id INTEGER PRIMARY KEY CHECK(id=1),account TEXT NOT NULL,mode TEXT NOT NULL)")
            db.execute("INSERT OR IGNORE INTO identity VALUES(1,?,'demo_commission_close')",(self.account,))
            if db.execute("SELECT account,mode FROM identity WHERE id=1").fetchone()!=(self.account,"demo_commission_close"):raise b.BrokerError("close journal mismatch")
            db.execute("CREATE TABLE IF NOT EXISTS close_request(id INTEGER PRIMARY KEY CHECK(id=1),body TEXT NOT NULL,symbol TEXT NOT NULL,opening_id INTEGER NOT NULL,approval TEXT NOT NULL,status TEXT NOT NULL,receipt TEXT)")
    def connect(self):
        db=sqlite3.connect(self.path,timeout=5);db.execute("PRAGMA synchronous=FULL");return db
    def read(self):
        with self.connect() as db:r=db.execute("SELECT body,symbol,opening_id,status,receipt FROM close_request WHERE id=1").fetchone()
        if not r:return None
        return dict(body=json.loads(r[0]),symbol=r[1],opening_id=r[2],status=r[3],receipt=json.loads(r[4]) if r[4] else None)
    def store(self,result):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT receipt FROM close_request WHERE id=1").fetchone()
            if not row:raise b.BrokerError("missing close intent")
            if row[0]:
                old=json.loads(row[0])
                if old["order_id"]!=result["order_id"] or result["reported_filled"]<old["reported_filled"] or (old["terminal"] and old!=result):raise b.BrokerError("close receipt conflict")
            db.execute("UPDATE close_request SET status=?,receipt=? WHERE id=1",("terminal_observed" if result["terminal"] else "acknowledged",canonical(result)))
    def submit(self,wire,body,expires,approved_digest):
        encoded=order_body(body)
        if body["side"]!="sell" or body["size"]!=1 or body["reduce_only"] is not True:raise b.BrokerError("reduce-only one-lot close required")
        if type(wire) is not Wire or str(wire._c["account_id"])!=self.account:raise b.BrokerError("wire mismatch")
        old=self.read()
        if old:
            if old["body"]!=body:raise b.BrokerError("different close already recorded")
            return old
        r,proof,s=check_open(self.opening,wire)
        if proof["quantity"]!=1 or body["product_id"]!=r["body"]["product_id"] or body["client_order_id"]==r["body"]["client_order_id"]:raise b.BrokerError("close not bound to verified open")
        now=int(time.time())
        if type(expires) is not int or not now<expires<=now+300:raise b.BrokerError("invalid approval expiry")
        expected=digest(self.account,r["symbol"],body,"close-"+str(proof["order_id"]),expires)
        if not isinstance(approved_digest,str) or not hmac.compare_digest(expected,approved_digest):raise b.BrokerError("close approval binding mismatch")
        p=wire.product(r["symbol"])
        if b.preview(p,r["symbol"],"sell",1,body["limit_price"],body["client_order_id"],reduce_only=True)["body"]!=body:raise b.BrokerError("close product mismatch")
        if int(time.time())>=expires:raise b.BrokerError("close approval expired")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT count(*) FROM close_request").fetchone()[0]:raise b.BrokerError("close already reserved")
            db.execute("INSERT INTO close_request VALUES(1,?,?,?,?,'uncertain',NULL)",(encoded,r["symbol"],proof["order_id"],expected))
        try:self.store(ack(wire._post(body),body,self.account))
        except (b.BrokerError,ValueError,KeyError,TypeError):pass
        return self.read()
    def recover(self,wire):
        if type(wire) is not Wire or str(wire._c["account_id"])!=self.account:raise b.BrokerError("wire mismatch")
        r=self.read()
        if not r:raise b.BrokerError("no close intent")
        try:self.store(ack(wire.lookup_owned(r["body"]["client_order_id"],r["receipt"]["order_id"] if r["receipt"] else None),r["body"],self.account))
        except (b.BrokerError,ValueError,KeyError,TypeError):pass
        return self.read()
    def verify(self,wire):
        if type(wire) is not Wire or str(wire._c["account_id"])!=self.account:raise b.BrokerError("wire mismatch")
        r=self.read();o=opening_record(self.opening)
        if not r:raise b.BrokerError("no close intent")
        s=wire.capture()
        if s["account"]!=self.account:raise b.BrokerError("account mismatch")
        a=fill_proof(o["receipt"],o["body"],o["symbol"],s["fills"],self.account)
        z=fill_proof(r["receipt"],r["body"],r["symbol"],s["fills"],self.account)
        if r["opening_id"]!=a["order_id"] or a["quantity"]!=1 or z["quantity"] not in (0,1) or set(a["fill_ids"])&set(z["fill_ids"]):raise b.BrokerError("invalid paired proofs")
        remaining=a["quantity"]-z["quantity"]
        expected={str(o["body"]["product_id"]):remaining} if remaining else {}
        if s["positions"]!=expected or s["open_count"]:raise b.BrokerError("closing position or orders mismatch")
        return dict(opening_fill_verified=True,closing_fill_verified=True,remaining_contracts=remaining,flat=remaining==0,review_required=remaining!=0,execution_enabled=False,opening=a,closing=z,
                    realized_pnl_verified=False,automatic_retry=False)

class Tests(unittest.TestCase):
    def setUp(self):
        self.d=tempfile.TemporaryDirectory();self.addCleanup(self.d.cleanup)
        self.w=Wire(dict(environment="delta-india-demo",account_id="1234574",api_key="fake",api_secret="fake"))
        self.o=CommissionJournal(Path(self.d.name)/"open.sqlite","1234574")
        self.c=CloseJournal(Path(self.d.name)/"close.sqlite",self.o)
        self.s="C-BTC-60000-311229";self.p=dict(symbol=self.s,id=1,contract_type="call_options",state="live",trading_status="operational",contract_value=".001",tick_size=".5",settlement_time="2029-12-31T12:00:00Z")
        self.body=b.preview(self.p,self.s,"buy",1,"10.5","ropt-open")["body"]
        self.close=b.preview(self.p,self.s,"sell",1,"10","ropt-close",reduce_only=True)["body"]
        self.w.product=lambda s:self.p;self.w.snapshot=lambda:dict(flat=True,account_verified=True,available_usd="739.29")
        self.w._post=lambda body:self.response(body,10)
        self.exp=int(time.time())+120
        self.o.submit_one(self.w,self.s,self.body,"1",self.exp,digest(self.o.account,self.s,self.body,"1",self.exp))
        self.fills={"f1":self.fill(self.body,10,"f1")}
        self.positions={"1":1};self.orders=0;self.calls=0
        self.w.capture=lambda:dict(account=self.o.account,positions=self.positions,open_count=self.orders,fills=self.fills)
        self.w._post=self.post
    def response(self,body,oid,filled=1):
        return dict(success=True,result=dict(id=oid,user_id=1234574,product_id=1,side=body["side"],size=1,client_order_id=body["client_order_id"],state="closed" if filled else "cancelled",unfilled_size=1-filled,average_fill_price=body["limit_price"] if filled else None))
    def fill(self,body,oid,fid):
        return dict(id=fid,product_id="1",symbol=self.s,size=1,side=body["side"],price=body["limit_price"],order_id=str(oid),type="normal",commission=".001",settling_asset="USD")
    def post(self,body):
        self.calls+=1
        return self.response(body,11)
    def submit(self,body=None,approval=None):
        body=self.close if body is None else body
        return self.c.submit(self.w,body,self.exp,approval if approval is not None else digest(self.o.account,self.s,body,"close-10",self.exp))
    def test_close_once(self):
        self.assertEqual(self.submit()["status"],"terminal_observed");self.submit();self.assertEqual(self.calls,1)
    def test_wrong_approval(self):
        with self.assertRaises(b.BrokerError):self.submit(approval="wrong")
        self.assertEqual(self.calls,0)
    def test_reduce_only(self):
        with self.assertRaises(b.BrokerError):self.submit(dict(self.close,reduce_only=False))
    def test_open_fill_missing(self):
        self.fills={}
        with self.assertRaises(b.BrokerError):self.submit()
    def test_unrelated_position(self):
        self.positions["2"]=1
        with self.assertRaises(b.BrokerError):self.submit()
    def test_wrong_product(self):
        with self.assertRaises(b.BrokerError):self.submit(dict(self.close,product_id=2))
    def test_pending(self):
        self.orders=1
        with self.assertRaises(b.BrokerError):self.submit()
    def test_uncertain_restart(self):
        self.w._post=lambda x:(_ for _ in ()).throw(b.BrokerError("timeout"))
        self.assertEqual(self.submit()["status"],"uncertain")
        self.c=CloseJournal(self.c.path,self.o);self.w._post=self.post
        self.assertEqual(self.submit()["status"],"uncertain");self.assertEqual(self.calls,0)
        self.w.lookup_owned=lambda *a:self.response(self.close,11)
        self.assertEqual(self.c.recover(self.w)["status"],"terminal_observed")
    def test_full_verified(self):
        self.submit();self.fills["f2"]=self.fill(self.close,11,"f2");self.positions={}
        self.assertTrue(self.c.verify(self.w)["flat"])
    def test_ack_not_fill(self):
        self.submit()
        with self.assertRaises(b.BrokerError):self.c.verify(self.w)
    def test_zero_fill(self):
        self.w._post=lambda x:self.response(x,11,0);self.submit()
        self.assertTrue(self.c.verify(self.w)["review_required"])
    def test_no_unexpected_flat(self):
        self.submit();self.fills["f2"]=self.fill(self.close,11,"f2")
        with self.assertRaises(b.BrokerError):self.c.verify(self.w)
    def test_fee_and_price(self):
        r=opening_record(self.o);self.fills["f1"]["price"]="11"
        with self.assertRaises(b.BrokerError):fill_proof(r["receipt"],r["body"],self.s,self.fills,self.o.account)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    p.error("no live submission CLI; use --self-test")
