"""Durable read-only Options account lifecycle evidence.
Persist the verified flat commissioning baseline, detect later account changes,
and replay a bounded hash-linked history. Never adopt or transmit orders.
"""
import argparse, hashlib, json, math, os, pathlib, sqlite3, tempfile, time, unittest
import demo_broker as b
from close_recovery_audit import classify,load_journal,publish
from exchange_reconcile import Reader

MAX_EVENTS=10000
GENESIS="0"*64

def canonical(x):return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False)
def digest(x):return hashlib.sha256(canonical(x).encode()).hexdigest()

def normalize(snapshot,account,now):
    if snapshot.get("account")!=account or not account.endswith("4574"):
        raise b.BrokerError("account identity mismatch")
    started,ended=snapshot["started"],snapshot["ended"]
    if type(started) is not int or type(ended) is not int or not started<=ended<=now or now-ended>30 or ended-started>90:
        raise b.BrokerError("stale or incoherent account capture")
    pos=snapshot["positions"];fills=snapshot["fills"];orders=snapshot["open_count"]
    if not isinstance(pos,dict) or len(pos)>100 or any(not isinstance(k,str) or not k.isdigit() or type(v) is not int or not v for k,v in pos.items()):
        raise b.BrokerError("invalid position map")
    if type(orders) is not int or not 0<=orders<=200:raise b.BrokerError("invalid order count")
    if not isinstance(fills,dict) or len(fills)>500:raise b.BrokerError("invalid fill map")
    evidence={}
    for key,f in fills.items():
        if not isinstance(key,str) or key!=f.get("id") or not math.isfinite(f["created_at"]) or f["created_at"]>ended+1:
            raise b.BrokerError("invalid fill identity or timestamp")
        evidence[key]=digest(f)
    avail=b.number(snapshot["available_usd"])
    if avail<0:raise b.BrokerError("invalid wallet balance")
    return dict(started=started,ended=ended,positions=pos,open_count=orders,
                fill_digests=evidence,available_usd=str(avail))

class Ledger:
    def __init__(self,path,account):
        if not isinstance(account,str) or not account.isdigit() or not account.endswith("4574"):
            raise b.BrokerError("unexpected account")
        self.path=pathlib.Path(path);self.account=account
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS identity(id INTEGER PRIMARY KEY CHECK(id=1),account TEXT NOT NULL,mode TEXT NOT NULL)")
            db.execute("INSERT OR IGNORE INTO identity VALUES(1,?,'read_only_lifecycle_v1')",(account,))
            if db.execute("SELECT account,mode FROM identity WHERE id=1").fetchone()!=(account,"read_only_lifecycle_v1"):raise b.BrokerError("ledger identity mismatch")
            db.execute("CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY,stamp INTEGER NOT NULL,payload TEXT NOT NULL,previous_hash TEXT NOT NULL,event_hash TEXT NOT NULL UNIQUE)")
    def connect(self):
        db=sqlite3.connect(self.path,timeout=5)
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA max_page_count=65536")
        return db
    def replay(self,db):
        prev=GENESIS;seq=0;last=None;baseline=None;review=False
        for n,stamp,raw,p,h in db.execute("SELECT seq,stamp,payload,previous_hash,event_hash FROM events ORDER BY seq"):
            obj=json.loads(raw)
            if n!=seq+1 or p!=prev or h!=digest([self.account,n,stamp,p,obj]) or stamp!=obj["snapshot"]["ended"]:
                raise b.BrokerError("lifecycle hash chain mismatch")
            if last and stamp<last["snapshot"]["ended"]:raise b.BrokerError("event time regression")
            if n==1:
                if obj["status"]!="commissioning_baseline" or obj["snapshot"]["positions"] or obj["snapshot"]["open_count"]:
                    raise b.BrokerError("invalid genesis")
                baseline=obj
            elif obj["status"] not in ("unchanged","review_required"):raise b.BrokerError("invalid event status")
            if obj["status"]=="review_required":review=True
            if review and obj["status"]=="unchanged":raise b.BrokerError("review latch cleared")
            prev=h;seq=n;last=obj
            if seq>MAX_EVENTS:raise b.BrokerError("ledger capacity")
        return seq,prev,baseline,last,review
    def record(self,snapshot,now,closure=None):
        s=normalize(snapshot,self.account,now)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            seq,prev,base,last,review=self.replay(db)
            if seq>=MAX_EVENTS:raise b.BrokerError("ledger capacity")
            if not seq:
                if not isinstance(closure,dict) or closure.get("account_suffix")!="4574" or closure.get("flat") is not True or closure.get("review_required") is not False or closure.get("status") not in ("external_closure_reconciled","journal_closure_reconciled") or closure.get("observed_at")!=s["ended"] or s["positions"] or s["open_count"]:
                    raise b.BrokerError("fresh reconciled commissioning baseline required")
                obj=dict(status="commissioning_baseline",snapshot=s,closure_digest=digest(closure),reasons=[])
            else:
                if s["ended"]<last["snapshot"]["ended"]:raise b.BrokerError("capture time regression")
                before=base["snapshot"];reasons=[]
                if s["positions"]:reasons.append("unexpected_position")
                if s["open_count"]:reasons.append("unexpected_pending_order")
                if set(s["fill_digests"])-set(before["fill_digests"]):reasons.append("new_fill")
                if set(before["fill_digests"])-set(s["fill_digests"]):reasons.append("incomplete_history")
                if any(s["fill_digests"][k]!=before["fill_digests"][k] for k in set(s["fill_digests"])&set(before["fill_digests"])):reasons.append("changed_fill")
                if b.number(s["available_usd"])!=b.number(before["available_usd"]):reasons.append("wallet_changed")
                if review:reasons.append("prior_review_latched")
                obj=dict(status="review_required" if reasons else "unchanged",snapshot=s,reasons=reasons)
                if s==last["snapshot"] and obj["status"]==last["status"] and obj["reasons"]==last["reasons"]:
                    return self.report(seq,prev,base,last,review)
            stamp=s["ended"];n=seq+1;h=digest([self.account,n,stamp,prev,obj])
            db.execute("INSERT INTO events VALUES(?,?,?,?,?)",(n,stamp,canonical(obj),prev,h))
            return self.report(n,h,base or obj,obj,review or obj["status"]=="review_required")
    def report(self,seq,head,base,last,review):
        return dict(account_suffix=self.account[-4:],events=seq,head_hash=head,baseline_recorded=base is not None,
                    observed_at=last["snapshot"]["ended"] if last else None,
                    latest_status=last["status"] if last else "empty",
                    positions=len(last["snapshot"]["positions"]) if last else None,
                    open_pending_orders=last["snapshot"]["open_count"] if last else None,
                    reasons=last["reasons"] if last else [],review_required=review,
                    chain_verified=True,account_snapshot_atomic=False,automatic_adoption=False,
                    execution_enabled=False,mode="read_only_evidence")
    def recover(self):
        with self.connect() as db:
            db.execute("BEGIN")
            return self.report(*self.replay(db))

def live_check(path):
    root=pathlib.Path("/var/lib/recover-options-commission")
    w=Reader(b.credentials());account=str(w._c["account_id"])
    o=load_journal(root/"open.sqlite","commission","demo_commission",account)
    c=load_journal(root/"close.sqlite","close_request","demo_commission_close",account)
    p=w.product(o["symbol"])
    if p["id"]!=o["body"]["product_id"]:raise b.BrokerError("contract identity mismatch")
    s=w.capture()
    ledger=Ledger(path,account)
    recovered=ledger.recover()
    closure=None
    if not recovered["baseline_recorded"]:
        closure=classify(account,o,c,s,p["contract_value"])
    r=ledger.record(s,int(time.time()),closure)
    again=Ledger(path,account).recover()
    if r!=again:raise b.BrokerError("restart replay differs")
    return dict(again,reopen_replay_verified=True,prior_events=recovered["events"])

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.p=pathlib.Path(self.tmp.name)/"ledger.sqlite";self.a="1234574";self.l=Ledger(self.p,self.a)
        self.s=dict(account=self.a,started=99,ended=100,positions={},open_count=0,available_usd="739.33",fills={"f1":dict(id="f1",created_at=90,price="1")})
        self.c=dict(account_suffix="4574",flat=True,review_required=False,status="external_closure_reconciled",observed_at=100)
    def init(self):return self.l.record(self.s,100,self.c)
    def later(self,**kw):return dict(self.s,started=101,ended=102,**kw) if not kw else dict(dict(self.s,started=101,ended=102),**kw)
    def test_genesis(self):
        r=self.init();self.assertEqual(r["events"],1);self.assertEqual(r,Ledger(self.p,self.a).recover())
    def test_no_genesis(self):
        with self.assertRaises(b.BrokerError):self.l.record(self.s,100)
    def test_unchanged(self):
        self.init();r=self.l.record(self.later(),102);self.assertEqual(r["latest_status"],"unchanged")
    def test_position(self):
        self.init();r=self.l.record(self.later(positions={"1":1}),102);self.assertIn("unexpected_position",r["reasons"])
    def test_latch(self):
        self.init();self.l.record(self.later(open_count=1),102)
        r=Ledger(self.p,self.a).record(dict(self.s,started=103,ended=104),104)
        self.assertTrue(r["review_required"]);self.assertIn("prior_review_latched",r["reasons"])
    def test_new_fill(self):
        self.init();f=dict(self.s["fills"],f2=dict(id="f2",created_at=101));r=self.l.record(self.later(fills=f),102);self.assertIn("new_fill",r["reasons"])
    def test_changed_fill(self):
        self.init();r=self.l.record(self.later(fills={"f1":dict(id="f1",created_at=90,price="2")}),102);self.assertIn("changed_fill",r["reasons"])
    def test_missing_fill(self):
        self.init();r=self.l.record(self.later(fills={}),102);self.assertIn("incomplete_history",r["reasons"])
    def test_wallet(self):
        self.init();r=self.l.record(self.later(available_usd="700"),102);self.assertIn("wallet_changed",r["reasons"])
    def test_stale(self):
        self.init()
        with self.assertRaises(b.BrokerError):self.l.record(self.later(),133)
    def test_identity(self):
        self.init()
        with self.assertRaises(b.BrokerError):Ledger(self.p,"9994574")
    def test_tamper(self):
        self.init()
        with self.l.connect() as db:db.execute("UPDATE events SET event_hash=? WHERE seq=1",("f"*64,))
        with self.assertRaises(b.BrokerError):self.l.recover()
    def test_no_trade(self):
        r=self.init();self.assertFalse(r["execution_enabled"]);self.assertFalse(r["automatic_adoption"])

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");p.add_argument("--check",action="store_true");p.add_argument("--db");p.add_argument("--output");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not a.check or not a.db:p.error("read-only account diagnostics only")
    try:
        os.umask(0o077);r=live_check(a.db)
        if a.output:publish(a.output,r)
        print(json.dumps(r,allow_nan=False))
    except b.BrokerError as e:print(json.dumps({"error":str(e),"execution_enabled":False}));raise SystemExit(1)
    except Exception as e:print(json.dumps({"error":type(e).__name__,"execution_enabled":False}));raise SystemExit(1)
