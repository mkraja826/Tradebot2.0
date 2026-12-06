"""Read-only closing incident recovery and manual closure evidence.

Distinguishes terminal zero-fill, uncertain acknowledgement, external closure
and position mismatch. Never transmits, retries or constructs orders.
"""
import argparse, hashlib, json, math, os, pathlib, sqlite3, tempfile, unittest
import demo_broker as b
from commission_close import fill_proof

def classify(account,opening,closing,snapshot,multiplier):
    if snapshot["account"]!=account or not account.endswith("4574"):
        raise b.BrokerError("account mismatch")
    result=dict(account_suffix=account[-4:],execution_enabled=False,
                automatic_retry=False,observed_at=snapshot["ended"],
                account_snapshot_atomic=False)
    if not opening or not closing or not opening.get("receipt") or not closing.get("receipt"):
        return dict(result,status="unresolved_receipt",review_required=True)
    if opening["status"]!="terminal_observed" or closing["status"]!="terminal_observed":
        return dict(result,status="unresolved_receipt",review_required=True)
    ob,cb=opening["body"],closing["body"]
    symbol=opening["symbol"];pid=str(ob["product_id"])
    if (closing["symbol"]!=symbol or cb["product_id"]!=ob["product_id"] or
        ob["side"]!="buy" or cb["side"]!="sell" or cb["reduce_only"] is not True or
        ob["size"]!=1 or cb["size"]!=1 or closing["opening_id"]!=opening["receipt"]["order_id"]):
        raise b.BrokerError("journal pairing mismatch")
    fs=snapshot["fills"]
    a=fill_proof(opening["receipt"],ob,symbol,fs,account)
    z=fill_proof(closing["receipt"],cb,symbol,fs,account)
    if a["order_id"]==z["order_id"] or set(a["fill_ids"])&set(z["fill_ids"]):
        raise b.BrokerError("receipt identity collision")
    if a["quantity"]!=1:raise b.BrokerError("one filled opening required")
    opening_time=max(fs[k]["created_at"] for k in a["fill_ids"])
    if not math.isfinite(opening_time):raise b.BrokerError("invalid opening timestamp")
    external=[]
    for f in fs.values():
        if f["product_id"]!=pid or f["id"] in a["fill_ids"] or f["id"] in z["fill_ids"]:continue
        stamp=f["created_at"]
        if not math.isfinite(stamp):raise b.BrokerError("invalid external fill timestamp")
        if stamp<=opening_time:continue
        if f["symbol"]!=symbol or f["side"]!="sell" or f["type"]!="normal" or f["settling_asset"]!="USD" or type(f["size"]) is not int or f["size"]<=0:
            return dict(result,status="unexpected_external_activity",review_required=True)
        if b.number(f["price"])<=0:raise b.BrokerError("invalid external price")
        external.append(f)
    eq=sum(f["size"] for f in external)
    remaining=a["quantity"]-z["quantity"]-eq
    expected={pid:remaining} if remaining else {}
    common=dict(result,symbol=symbol,opening_order_id=a["order_id"],
                original_close_order_id=z["order_id"],opening_quantity=a["quantity"],
                original_close_quantity=z["quantity"],external_close_quantity=eq,
                remaining_contracts=remaining,open_pending_orders=snapshot["open_count"],
                external_fill_ids=sorted(f["id"] for f in external))
    if remaining<0 or snapshot["positions"]!=expected or snapshot["open_count"]:
        return dict(common,status="position_or_order_mismatch",review_required=True)
    if remaining:
        return dict(common,status="terminal_unfilled_close" if z["quantity"]==0 else "remaining_position",review_required=True)
    mult=b.number(multiplier)
    if mult<=0:raise b.BrokerError("invalid multiplier")
    gross=(b.number(z["price_total"])+sum((b.number(f["price"])*f["size"] for f in external),b.number(0))-b.number(a["price_total"]))*mult
    fees=b.number(a["commission_usd"])+b.number(z["commission_usd"])+sum((b.number(f["commission"]) for f in external),b.number(0))
    return dict(common,status="external_closure_reconciled" if external else "journal_closure_reconciled",
                review_required=False,flat=True,estimated_gross_usd=str(gross),
                observed_commissions_usd=str(fees),estimated_net_usd=str(gross-fees),
                wallet_reconciled=False,external_order_ownership_verified=False)

def load_journal(path,table,mode,account):
    # Existing commissioning journals are opened read-only, never mutated.
    p=pathlib.Path(path)
    with sqlite3.connect(p.resolve().as_uri()+"?mode=ro",uri=True) as db:
        if db.execute("SELECT account,mode FROM identity WHERE id=1").fetchone()!=(account,mode):
            raise b.BrokerError("journal identity mismatch")
        fields="body,symbol,status,receipt"+(",opening_id" if table=="close_request" else "")
        rows=db.execute("SELECT "+fields+" FROM "+table).fetchall()
        if len(rows)!=1:raise b.BrokerError("expected single commissioning request")
        r=rows[0]
        out=dict(body=json.loads(r[0]),symbol=r[1],status=r[2],receipt=json.loads(r[3]) if r[3] else None)
        if table=="close_request":out["opening_id"]=r[4]
        return out

def publish(path,result):
    p=pathlib.Path(path);data=json.dumps(result,sort_keys=True,allow_nan=False).encode()
    if len(data)>16384:raise ValueError("report too large")
    fd,tmp=tempfile.mkstemp(prefix=".recovery-",dir=p.parent)
    try:
        with os.fdopen(fd,"wb") as f:f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(tmp,p)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

class Tests(unittest.TestCase):
    def fixture(self):
        a=dict(body=dict(product_id=1,side="buy",size=1,limit_price="10"),symbol="C-BTC-100-071226",status="terminal_observed",receipt=dict(terminal=True,order_id=10,reported_filled=1,average_fill_price="10"))
        z=dict(body=dict(product_id=1,side="sell",size=1,limit_price="9",reduce_only=True),symbol=a["symbol"],status="terminal_observed",opening_id=10,receipt=dict(terminal=True,order_id=11,reported_filled=0))
        f=dict(id="f1",order_id="10",product_id="1",symbol=a["symbol"],side="buy",size=1,price="10",commission=".01",type="normal",settling_asset="USD",created_at=100)
        s=dict(account="1234574",ended=200,positions={"1":1},open_count=0,fills={"f1":f})
        return a,z,s
    def run_case(self,a,z,s):return classify("1234574",a,z,s,".001")
    def external(self,s,**kw):
        f=dict(s["fills"]["f1"],id="f2",order_id="12",side="sell",price="20",commission=".001",created_at=110)
        f.update(kw);s["fills"]["f2"]=f;s["positions"]={}
    def test_terminal_zero(self):
        self.assertEqual(self.run_case(*self.fixture())["status"],"terminal_unfilled_close")
    def test_unknown(self):
        a,z,s=self.fixture();z["status"]="uncertain";self.assertEqual(self.run_case(a,z,s)["status"],"unresolved_receipt")
    def test_external(self):
        a,z,s=self.fixture();self.external(s)
        r=self.run_case(a,z,s);self.assertEqual(r["status"],"external_closure_reconciled");self.assertTrue(r["flat"]);self.assertEqual(b.number(r["estimated_net_usd"]),b.number("-.001"))
    def test_flat_not_enough(self):
        a,z,s=self.fixture();s["positions"]={}
        self.assertEqual(self.run_case(a,z,s)["status"],"position_or_order_mismatch")
    def test_pending(self):
        a,z,s=self.fixture();self.external(s);s["open_count"]=1
        self.assertTrue(self.run_case(a,z,s)["review_required"])
    def test_unrelated_buy(self):
        a,z,s=self.fixture();self.external(s,side="buy")
        self.assertEqual(self.run_case(a,z,s)["status"],"unexpected_external_activity")
    def test_overclose(self):
        a,z,s=self.fixture();self.external(s,size=2)
        self.assertTrue(self.run_case(a,z,s)["review_required"])
    def test_wrong_account(self):
        a,z,s=self.fixture();s["account"]="9994574"
        with self.assertRaises(b.BrokerError):self.run_case(a,z,s)
    def test_paired(self):
        a,z,s=self.fixture();self.external(s,order_id="11");z["receipt"].update(reported_filled=1,average_fill_price="20")
        self.assertEqual(self.run_case(a,z,s)["status"],"journal_closure_reconciled")
    def test_publish(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"report.json";publish(p,{"x":1});self.assertEqual(json.loads(p.read_text()),{"x":1})

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");p.add_argument("--check",action="store_true");p.add_argument("--output");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not a.check:p.error("read-only check or self-test")
    from demo_wire import Wire
    try:
        os.umask(0o077);w=Wire(b.credentials());account=str(w._c["account_id"])
        root=pathlib.Path("/var/lib/recover-options-commission")
        o=load_journal(root/"open.sqlite","commission","demo_commission",account)
        c=load_journal(root/"close.sqlite","close_request","demo_commission_close",account)
        s=w.capture();p=w.product(o["symbol"])
        if p["id"]!=o["body"]["product_id"]:raise b.BrokerError("contract mismatch")
        r=classify(account,o,c,s,p["contract_value"])
        if a.output:publish(a.output,r)
        print(json.dumps(r,allow_nan=False))
    except b.BrokerError as e:print(json.dumps({"error":str(e),"execution_enabled":False}));raise SystemExit(1)
    except Exception as e:print(json.dumps({"error":type(e).__name__,"execution_enabled":False}));raise SystemExit(1)
