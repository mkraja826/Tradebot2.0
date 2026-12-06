"""Read-only demo exchange reconciliation. No order submission or position adoption."""
import argparse, collections, datetime, json, os, pathlib, re, sqlite3, tempfile, time, unittest
import demo_broker as broker
from urllib.parse import urlencode, parse_qsl

MAX_ROWS=50
SYMBOL=re.compile(r"[CP]-(BTC|ETH)-\d+(?:\.\d+)?-\d{6}")
def integer(v):
    n=broker.number(v)
    if n!=n.to_integral_value():raise broker.BrokerError("nonintegral contract size")
    return int(n)
def ident(v):
    if isinstance(v,bool) or not isinstance(v,(int,str)) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}",str(v)):raise broker.BrokerError("invalid exchange identifier")
    return str(v)
def result_rows(obj):
    rows=obj.get("result")
    if obj.get("success") is not True or not isinstance(rows,list) or any(not isinstance(r,dict) for r in rows):raise broker.BrokerError("invalid exchange result")
    if (obj.get("meta") or {}).get("after"):raise broker.BrokerError("paginated result requires review")
    return rows
def account_check(row,account):
    if "user_id" in row and str(row["user_id"])!=account:raise broker.BrokerError("account identity mismatch")
def normalize_positions(rows,account):
    out={}
    for r in rows:
        account_check(r,account)
        n=integer(r["size"])
        if not n:continue
        k=ident(r["product_id"])
        if k in out:raise broker.BrokerError("duplicate position")
        out[k]=n
    return out
def normalize_fills(rows,account):
    out={}
    for r in rows:
        account_check(r,account)
        key=ident(r["id"]);p=ident(r["product_id"])
        side=r.get("side");n=integer(r["size"]);price=broker.number(r["price"])
        if side not in ("buy","sell") or n<=0 or price<0:raise broker.BrokerError("invalid fill economics")
        stamp=datetime.datetime.fromisoformat(str(r["created_at"]).replace("Z","+00:00"))
        if stamp.tzinfo is None:raise broker.BrokerError("missing fill timezone")
        typ=r.get("fill_type")
        if typ not in ("normal","liquidation","adl","settlement","otc"):raise broker.BrokerError("unknown fill type")
        sym=r.get("product_symbol")
        if not isinstance(sym,str) or not sym:raise broker.BrokerError("missing symbol")
        data=dict(id=key,product_id=p,symbol=sym,size=n,side=side,price=str(price),order_id=ident(r["order_id"]),
                  type=typ,created_at=stamp.timestamp(),commission=str(broker.number(r["commission"])),
                  settling_asset=r.get("settling_asset_symbol"))
        if key in out and out[key]!=data:raise broker.BrokerError("conflicting duplicate fill")
        out[key]=data
    return out

class Reader(broker.DemoReadOnly):
    def private_allowed(self,path,query):
        if path not in ("/v2/fills","/v2/orders/history"):
            return super().private_allowed(path,query)
        # Validate each request locally; no shared policy mutation during paging.
        if not isinstance(query,str) or not query.startswith("?"):return False
        pairs=parse_qsl(query[1:],keep_blank_values=True)
        params=dict(pairs)
        if len(params)!=len(pairs) or params.get("page_size")!="50":return False
        if set(params) not in ({"page_size"},{"page_size","after"}):return False
        if "after" in params and not 0<len(params["after"])<=2048:return False
        return query=="?"+urlencode(params)

    def history(self,path):
        # Fixed documented GET routes, bounded pagination; no writes.
        if path not in ("/v2/fills","/v2/orders/history"):raise broker.BrokerError("history endpoint not allowed")
        rows=[];cursor=None;seen=set()
        for _ in range(10):
            params={"page_size":50}
            if cursor:params["after"]=cursor
            q="?"+urlencode(params)
            obj=self.get(path,q)
            batch=obj.get("result")
            if obj.get("success") is not True or not isinstance(batch,list) or len(batch)>50 or any(not isinstance(r,dict) for r in batch):
                raise broker.BrokerError("invalid history page")
            rows.extend(batch)
            cursor=(obj.get("meta") or {}).get("after")
            if not cursor:return rows
            if not isinstance(cursor,str) or len(cursor)>2048 or cursor in seen:
                raise broker.BrokerError("invalid or repeated history cursor")
            seen.add(cursor)
        raise broker.BrokerError("history exceeds 500-row bounded review")
    def capture(self):
        start=int(time.time())
        snap=self.snapshot()
        pos=result_rows(self.get("/v2/positions/margined"))
        opened=result_rows(self.get("/v2/orders","?state=open&page_size=100"))
        pending=result_rows(self.get("/v2/orders","?state=pending&page_size=100"))
        fills=self.history("/v2/fills");orders=self.history("/v2/orders/history")
        # Repeat positions, orders and identity; non-atomic exchange reads are not proof of a synchronized snapshot.
        end=self.snapshot()
        account=str(self._c["account_id"])
        positions=normalize_positions(pos,account)
        for r in opened+pending+orders:account_check(r,account)
        if (snap["positions"],snap["open_orders"],snap["pending_orders"])!=(len(positions),len(opened),len(pending)) or any(snap[k]!=end[k] for k in ("positions","open_orders","pending_orders")):
            raise broker.BrokerError("account changed during capture")
        return dict(account=account,started=start,ended=int(time.time()),positions=positions,open_count=len(opened)+len(pending),fills=normalize_fills(fills,account),history_count=len(orders),available_usd=end["available_usd"])

def report(snapshot,expected=None,owned_order_ids=()):
    # expected is independently reconciled real journal state, never Simulator state.
    actual=snapshot["positions"]
    expected={} if expected is None else expected
    unknown=[f for f in snapshot["fills"].values() if f["order_id"] not in owned_order_ids]
    return dict(account_suffix=snapshot["account"][-4:],available_usd=snapshot["available_usd"],
        positions=len(actual),open_pending_orders=snapshot["open_count"],
        recent_unique_fills=len(snapshot["fills"]),recent_order_history=snapshot["history_count"],
        non_options_recent_fills=sum(not SYMBOL.fullmatch(f["symbol"]) for f in snapshot["fills"].values()),
        unowned_recent_fills=len(unknown),position_matches=actual==expected,
        review_required=actual!=expected or bool(snapshot["open_count"]) or bool(unknown),
        account_read_verified=True,execution_enabled=False,automatic_adoption=False,
        synchronized_snapshot_verified=False,fill_ownership_verified=False,
        history_scope="up to 10 pages per endpoint; fails if incomplete",observed_at=snapshot["ended"])

def persist(path,snapshot):
    """Isolated evidence journal; no actual execution state is reconstructed."""
    p=pathlib.Path(path)
    if not p.parent.is_dir():raise ValueError("missing state directory")
    with sqlite3.connect(p,timeout=5) as db:
        db.execute("PRAGMA max_page_count=4096")
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS identity (id INTEGER PRIMARY KEY CHECK(id=1),account TEXT NOT NULL)")
        db.execute("INSERT OR IGNORE INTO identity VALUES(1,?)",(snapshot["account"],))
        if db.execute("SELECT account FROM identity WHERE id=1").fetchone()!=(snapshot["account"],):raise broker.BrokerError("journal account mismatch")
        db.execute("CREATE TABLE IF NOT EXISTS observed_fills(id TEXT PRIMARY KEY,payload TEXT NOT NULL)")
        for key,row in snapshot["fills"].items():
            data=json.dumps(row,sort_keys=True,allow_nan=False)
            old=db.execute("SELECT payload FROM observed_fills WHERE id=?",(key,)).fetchone()
            if old and old[0]!=data:raise broker.BrokerError("persistent receipt conflict")
            db.execute("INSERT OR IGNORE INTO observed_fills VALUES(?,?)",(key,data))
        db.execute("CREATE TABLE IF NOT EXISTS latest(id INTEGER PRIMARY KEY CHECK(id=1),report TEXT NOT NULL)")
        db.execute("INSERT INTO latest VALUES(1,?) ON CONFLICT(id) DO UPDATE SET report=excluded.report",(json.dumps(report(snapshot),allow_nan=False),))
        return db.execute("SELECT count(*) FROM observed_fills").fetchone()[0]

class Tests(unittest.TestCase):
    def fill(self,**kw):
        r=dict(id="f1",product_id=1,product_symbol="C-BTC-60000-071226",size="2",side="buy",price="12",commission=".1",created_at="2026-12-06T12:00:00Z",order_id="o1",fill_type="normal",settling_asset_symbol="USD")
        r.update(kw);return r
    def snapshot(self,**kw):
        s=dict(account="1234574",positions={},open_count=0,fills={},history_count=0,available_usd="739.29",ended=1796570000)
        s.update(kw);return s
    def test_empty(self):self.assertFalse(report(self.snapshot())["review_required"])
    def test_position(self):self.assertTrue(report(self.snapshot(positions={"1":2}))["review_required"])
    def test_unowned(self):self.assertTrue(report(self.snapshot(fills=normalize_fills([self.fill()],"1234574")))["review_required"])
    def test_pending(self):self.assertTrue(report(self.snapshot(open_count=1))["review_required"])
    def test_dedup(self):self.assertEqual(len(normalize_fills([self.fill(),self.fill()],"1234574")),1)
    def test_conflict(self):
        with self.assertRaises(broker.BrokerError):normalize_fills([self.fill(),self.fill(size="3")],"1234574")
    def test_fractional(self):
        with self.assertRaises(broker.BrokerError):normalize_fills([self.fill(size="1.5")],"1234574")
    def test_account(self):
        with self.assertRaises(broker.BrokerError):normalize_positions([dict(user_id=2,product_id=1,size=1)],"1234574")
    def test_pagination(self):
        with self.assertRaises(broker.BrokerError):result_rows(dict(success=True,result=[],meta={"after":"next"}))
    def test_history_pagination(self):
        r=Reader(dict(environment="delta-india-demo",account_id="4574"))
        pages=iter([dict(success=True,result=[self.fill()],meta={"after":"a+b"}),dict(success=True,result=[self.fill(id="f2")],meta={})])
        r.get=lambda *a,**k:next(pages)
        self.assertEqual(len(r.history("/v2/fills")),2)
    def test_private_history_policy(self):
        r=Reader(dict(environment="delta-india-demo",account_id="4574"))
        before=dict(broker.ALLOWED)
        self.assertTrue(r.private_allowed("/v2/fills","?page_size=50&after=a%2Bb"))
        for q in ("", "?page_size=500", "?page_size=50&user_id=2", "?page_size=50&page_size=50", "?page_size=50&after="):
            self.assertFalse(r.private_allowed("/v2/fills",q))
        self.assertEqual(dict(broker.ALLOWED),before)
        self.assertFalse(r.private_allowed("/v2/orders",""))
    def test_cursor_cycle(self):
        r=Reader(dict(environment="delta-india-demo",account_id="4574"))
        r.get=lambda *a,**k:dict(success=True,result=[],meta={"after":"same"})
        with self.assertRaises(broker.BrokerError):r.history("/v2/fills")
    def test_settlement(self):self.assertEqual(normalize_fills([self.fill(fill_type="settlement",price="0")],"1234574")["f1"]["type"],"settlement")
    def test_restart(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"evidence.sqlite";s=self.snapshot(fills=normalize_fills([self.fill()],"1234574"))
            self.assertEqual(persist(p,s),1);self.assertEqual(persist(p,s),1)
            with self.assertRaises(broker.BrokerError):persist(p,self.snapshot(account="9994574"))
    def test_persist_conflict(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"evidence.sqlite";persist(p,self.snapshot(fills=normalize_fills([self.fill()],"1234574")))
            with self.assertRaises(broker.BrokerError):persist(p,self.snapshot(fills=normalize_fills([self.fill(price="13")],"1234574")))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");p.add_argument("--check",action="store_true");p.add_argument("--db");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not a.check:p.error("read-only check required")
    try:
        os.umask(0o077)
        s=Reader(broker.credentials()).capture();r=report(s)
        if a.db:r["durable_observed_fill_count"]=persist(a.db,s)
        print(json.dumps(r,allow_nan=False))
    except broker.BrokerError as e:print(json.dumps({"error":str(e),"execution_enabled":False}));raise SystemExit(1)
    except Exception as e:print(json.dumps({"error":type(e).__name__,"execution_enabled":False}));raise SystemExit(1)
