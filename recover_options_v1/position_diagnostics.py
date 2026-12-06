"""Read-only position basis and exit diagnostic integration.

A journaled opening acknowledgement alone is not position ownership evidence.
The live check audits the completed commissioning trade; synthetic test
fixtures exercise hypothetical exit diagnostics. No order construction or writes.
"""
import argparse, datetime, json, math, os, pathlib, re, tempfile, unittest
import demo_broker as b
from commission_close import fill_proof
from close_recovery_audit import classify,load_journal,publish
from exchange_reconcile import Reader
from strategies import Leg,metrics
from exits import Quote,evaluate

SYMBOL=re.compile(r"([CP])-(BTC|ETH)-(\d+(?:\.\d+)?)-(\d{6})")

def reconcile_basis(account,records,snapshot,products,now):
    """Reconstruct opening cost basis from independent fills. No adoption.
    Only complete, unchanged, explicitly journal-owned positions are eligible.
    """
    if snapshot["account"]!=account or not account.endswith("4574"):
        raise b.BrokerError("account mismatch")
    if not 0<=now-snapshot["ended"]<=30 or snapshot["open_count"]:
        raise b.BrokerError("stale snapshot or pending orders")
    if not 1<=len(records)<=4:raise b.BrokerError("unsupported bundle")
    fs=snapshot["fills"];seen=set();expected={};legs=[];fees=b.number(0);expiries=set();assets=set()
    for r in records:
        if r["status"]!="terminal_observed":raise b.BrokerError("unresolved opening")
        body=r["body"];symbol=r["symbol"];m=SYMBOL.fullmatch(symbol)
        if not m or body.get("reduce_only") is not False:raise b.BrokerError("invalid opening provenance")
        product=products.get(symbol)
        if not isinstance(product,dict) or product.get("symbol")!=symbol or product.get("id")!=body["product_id"]:raise b.BrokerError("product mismatch")
        if product.get("contract_type")!=("call_options" if m[1]=="C" else "put_options"):raise b.BrokerError("option type mismatch")
        mult=b.number(product["contract_value"])
        if mult<=0:raise b.BrokerError("invalid multiplier")
        expiry=datetime.datetime.fromisoformat(product["settlement_time"].replace("Z","+00:00"))
        if expiry.tzinfo is None or expiry.astimezone(datetime.timezone.utc).strftime("%d%m%y")!=m[4]:raise b.BrokerError("expiry mismatch")
        expiries.add(expiry.timestamp());assets.add(m[2])
        proof=fill_proof(r["receipt"],body,symbol,fs,account)
        qty=proof["quantity"]
        if qty<=0 or qty!=body["size"] or seen.intersection(proof["fill_ids"]):raise b.BrokerError("incomplete or duplicate opening")
        pid=str(body["product_id"])
        if pid in expected:raise b.BrokerError("duplicate contract")
        opening_times=[fs[k]["created_at"] for k in proof["fill_ids"]]
        if not all(math.isfinite(t) and t<=now for t in opening_times):raise b.BrokerError("invalid opening timestamps")
        # Later activity in the same contract invalidates this unchanged basis.
        if any(f["product_id"]==pid and f["id"] not in proof["fill_ids"] and f["created_at"]>=min(opening_times) for f in fs.values()):
            raise b.BrokerError("subsequent activity requires review")
        seen.update(proof["fill_ids"])
        signed=qty if body["side"]=="buy" else -qty
        expected[pid]=signed
        legs.append(Leg(m[1],float(m[3]),signed,float(b.number(proof["price_total"])/qty),float(mult)))
        fees+=b.number(proof["commission_usd"])
    if len(expiries)!=1 or len(assets)!=1 or snapshot["positions"]!=expected:raise b.BrokerError("bundle or account position mismatch")
    if fees<0:raise b.BrokerError("fee accounting requires review")
    m=metrics(legs,float(fees))
    if m["unlimited_loss"] or not m["max_loss"]:raise b.BrokerError("unsupported modeled loss")
    return dict(legs=legs,entry_fee=float(fees),expiry=next(iter(expiries)),asset=next(iter(assets)),
                fill_count=len(seen),position_match=True,entry_basis_verified=True)

def diagnostics(basis,quotes,now,exit_fee_reserve,previous_peak=0.,synthetic=False):
    # Only explicit test fixtures may claim verified quote metadata here.
    # Live quote provenance and fee reserves still require independent validation.
    if not synthetic:
        return dict(action="unavailable",reason="live_quote_provenance_not_verified",
                    entry_basis_verified=basis["entry_basis_verified"],execution_enabled=False)
    r=evaluate(basis["legs"],quotes,now,basis["expiry"],basis["entry_fee"],exit_fee_reserve,previous_peak,
               units_verified=True,timestamps_verified=True)
    return dict(r,synthetic=True,entry_basis_verified_in_fixture=True,execution_enabled=False)

def live_check():
    reader=Reader(b.credentials());account=str(reader._c["account_id"])
    root=pathlib.Path("/var/lib/recover-options-commission")
    o=load_journal(root/"open.sqlite","commission","demo_commission",account)
    c=load_journal(root/"close.sqlite","close_request","demo_commission_close",account)
    snapshot=reader.capture();product=reader.product(o["symbol"])
    if product["id"]!=o["body"]["product_id"]:raise b.BrokerError("contract identity mismatch")
    audit=classify(account,o,c,snapshot,product["contract_value"])
    flat=not snapshot["positions"] and not snapshot["open_count"]
    return dict(account_suffix=account[-4:],observed_at=snapshot["ended"],
        actual_positions=len(snapshot["positions"]),pending_orders=snapshot["open_count"],
        commissioning_status=audit["status"],flat=flat,closure_reconciled=audit.get("flat") is True,
        action="no_active_position" if flat and audit.get("flat") is True else "review_required",
        live_exit_diagnostics_exercised=False,actual_fill_basis_tested_on_open_position=False,
        estimated_closed_pnl_usd=audit.get("estimated_net_usd"),execution_enabled=False,automatic_adoption=False)

class Tests(unittest.TestCase):
    now=1796550000
    def fixture(self):
        records=[];fs={};products={}
        for i,(strike,side,premium) in enumerate(((100,"buy",5),(110,"sell",2)),1):
            symbol=f"C-BTC-{strike}-071226";oid=10+i;fid=f"f{i}"
            records.append(dict(status="terminal_observed",symbol=symbol,body=dict(product_id=i,side=side,size=1,limit_price=str(premium),reduce_only=False),receipt=dict(terminal=True,order_id=oid,reported_filled=1,average_fill_price=str(premium))))
            fs[fid]=dict(id=fid,product_id=str(i),symbol=symbol,side=side,size=1,price=str(premium),order_id=str(oid),type="normal",settling_asset="USD",commission=".1",created_at=self.now-100)
            products[symbol]=dict(id=i,symbol=symbol,contract_type="call_options",contract_value="1",settlement_time="2026-12-07T12:00:00Z")
        s=dict(account="1234574",ended=self.now,open_count=0,positions={"1":1,"2":-1},fills=fs)
        return records,s,products
    def basis(self,r,s,p):return reconcile_basis("1234574",r,s,p,self.now)
    def test_basis(self):
        r=self.basis(*self.fixture());self.assertEqual(r["entry_fee"],.2);self.assertEqual([l.premium for l in r["legs"]],[5,2])
    def test_wrong_account(self):
        r,s,p=self.fixture();s["account"]="9994574"
        with self.assertRaises(b.BrokerError):self.basis(r,s,p)
    def test_missing_fill(self):
        r,s,p=self.fixture();del s["fills"]["f2"]
        with self.assertRaises(b.BrokerError):self.basis(r,s,p)
    def test_unknown_position(self):
        r,s,p=self.fixture();s["positions"]["3"]=1
        with self.assertRaises(b.BrokerError):self.basis(r,s,p)
    def test_pending(self):
        r,s,p=self.fixture();s["open_count"]=1
        with self.assertRaises(b.BrokerError):self.basis(r,s,p)
    def test_stale(self):
        r,s,p=self.fixture();s["ended"]-=31
        with self.assertRaises(b.BrokerError):self.basis(r,s,p)
    def test_later_fill(self):
        r,s,p=self.fixture();s["fills"]["f3"]=dict(s["fills"]["f1"],id="f3",order_id="99",created_at=self.now-1)
        with self.assertRaises(b.BrokerError):self.basis(r,s,p)
    def test_unverified_live_quotes(self):
        r=diagnostics(self.basis(*self.fixture()),[],self.now,.1);self.assertEqual(r["action"],"unavailable")
    def test_synthetic_loss(self):
        qs=[Quote("C",100,2,2.1,self.now),Quote("C",110,.9,1,self.now)]
        r=diagnostics(self.basis(*self.fixture()),qs,self.now,.1,synthetic=True)
        self.assertIn("loss_threshold",r["reasons"]);self.assertFalse(r["execution_enabled"])
    def test_synthetic_profit(self):
        qs=[Quote("C",100,9,9.1,self.now),Quote("C",110,.9,1,self.now)]
        r=diagnostics(self.basis(*self.fixture()),qs,self.now,.1,synthetic=True)
        self.assertIn("profit_threshold",r["reasons"])
    def test_synthetic_trailing(self):
        qs=[Quote("C",100,6,6.1,self.now),Quote("C",110,1.9,2,self.now)]
        r=diagnostics(self.basis(*self.fixture()),qs,self.now,.1,previous_peak=3,synthetic=True)
        self.assertIn("profit_giveback",r["reasons"])

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");p.add_argument("--check",action="store_true");p.add_argument("--output");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not a.check:p.error("read-only check or synthetic tests")
    try:
        os.umask(0o077);r=live_check()
        if a.output:publish(a.output,r)
        print(json.dumps(r,allow_nan=False))
    except b.BrokerError as e:print(json.dumps({"error":str(e),"execution_enabled":False}));raise SystemExit(1)
    except Exception as e:print(json.dumps({"error":type(e).__name__,"execution_enabled":False}));raise SystemExit(1)
