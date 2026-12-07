"""Synthetic bundle exit orchestration; no broker transport or real fills."""
import argparse, dataclasses, datetime, hashlib, json, math, pathlib, sqlite3, tempfile, unittest
from bundle_preview import bindings, next_preview
from demo_broker import BrokerError
from execution_sim import Plan, Journal, fill, canonical, connection
from strategies import Leg
from exits import Policy, Quote, evaluate

def actual_synthetic_entry(sim):
    """Rebuild entry basis from simulated receipts, not planned premiums."""
    qty=[0]*len(sim.plan.legs);cash=[0.]*len(qty);fees=0.
    for encoded in sim.events.values():
        event=json.loads(encoded)
        if event["kind"]=="open_fill":
            i=event["leg"];qty[i]+=event["qty"];cash[i]+=event["qty"]*event["price"];fees+=event["fee"]
    if sim.phase()!="active" or any(q!=abs(l.qty) for q,l in zip(qty,sim.plan.legs)):raise ValueError("complete synthetic entry required")
    legs=[dataclasses.replace(l,premium=cash[i]/qty[i]) for i,l in enumerate(sim.plan.legs)]
    return legs,fees

def decide(journal,products,quotes,now,exit_fee_reserve,policy=Policy(),synthetic_metadata_verified=False):
    with connection(journal.path) as db:
        db.execute("BEGIN IMMEDIATE")
        return decide_in_transaction(journal,products,quotes,now,exit_fee_reserve,db,policy,synthetic_metadata_verified)


def decide_in_transaction(journal,products,quotes,now,exit_fee_reserve,db,policy=Policy(),synthetic_metadata_verified=False):
    """Atomically persist synthetic peak and close intent; preview only.
    The metadata flag certifies test inputs, never exchange data provenance.
    """
    if not isinstance(now,int) or isinstance(now,bool) or now<=0 or not isinstance(exit_fee_reserve,(int,float)) or isinstance(exit_fee_reserve,bool) or not math.isfinite(exit_fee_reserve) or exit_fee_reserve<0:
        raise ValueError("invalid evaluation inputs")
    base=dict(execution_enabled=False,synthetic=True,actual_fill_verified=False,calibrated=False)
    if synthetic_metadata_verified is not True:return dict(base,action="unavailable",reason="unverified_synthetic_metadata")
    # No real exchange metadata is promoted by this integration.
    if not db.in_transaction:raise ValueError("caller transaction required")
    sim=journal._replay(db)
    db.execute("CREATE TABLE IF NOT EXISTS exit_state(id INTEGER PRIMARY KEY CHECK(id=1),peak REAL NOT NULL,last_eval INTEGER NOT NULL,decision TEXT)")
    old=db.execute("SELECT peak,last_eval,decision FROM exit_state WHERE id=1").fetchone()
    peak,last,decision=old if old else (0.,0,None)
    if now<last:raise ValueError("out of order evaluation")
    if sim.phase()=="closed":return dict(base,action="closed",phase="closed")
    if sim.phase() not in ("active","closing_shorts","closing_longs"):
        return dict(base,action="unavailable",reason="entry_incomplete",phase=sim.phase())
    # Use exchange product schema, with fixture metadata in tests.
    try:
        bound=bindings(sim.plan,products,now)
    except (BrokerError,ValueError,KeyError,TypeError):
        return dict(base,action="unavailable",reason="product_or_settlement_review_required",phase=sim.phase())
    expiry=datetime.datetime.fromisoformat(bound[0][1]["settlement_time"].replace("Z","+00:00")).timestamp()
    if sim.phase()=="active":
        legs,entry_fee=actual_synthetic_entry(sim)
        qs=[]
        for l,(symbol,_) in zip(legs,bound):
            q=quotes.get(symbol)
            if not isinstance(q,dict) or q.get("valid_quote") is not True:
                return dict(base,action="unavailable",reason="incomplete_bundle_quotes")
            # Timestamp from explicit synthetic fixture, not receipt time.
            if q.get("received_at") is None or q.get("quote_timestamp") is None or not 0<=now-q["received_at"]<=policy.quote_age_seconds:
                return dict(base,action="unavailable",reason="stale_or_invalid_bundle_quote")
            qs.append(Quote(l.kind,l.strike,q["bid"],q["ask"],q["quote_timestamp"],*(q.get(k) for k in ("delta","gamma","theta","vega"))))
        result=evaluate(legs,qs,now,expiry,entry_fee,exit_fee_reserve,peak,policy,units_verified=True,timestamps_verified=True)
        if result["action"]=="unavailable":return dict(base,**{k:v for k,v in result.items() if k not in base})
        peak=result["peak_pnl"]
        if result["action"]=="review_bundle_exit":
            decision=canonical(result)
            event=dict(id="exit-"+hashlib.sha256((journal.digest+str(now)).encode()).hexdigest(),kind="request_close")
            sim.apply(event)
            journal._insert(db,event)
        db.execute("INSERT INTO exit_state VALUES(1,?,?,?) ON CONFLICT(id) DO UPDATE SET peak=excluded.peak,last_eval=excluded.last_eval,decision=excluded.decision",(peak,now,decision))
        if not sim.closing:return dict(base,action="monitor",diagnostic=result,phase=sim.phase())
    # An already-latched exit must survive missing/stale quotes and retries.
    # Never record a synthetic fill from an order preview.
    try:
        # Require current synthetic quote timestamps also during closing.
        for symbol,_ in bound:
            q=quotes.get(symbol,{})
            t=q.get("quote_timestamp")
            if not isinstance(t,(int,float)) or not math.isfinite(t) or not 0<=now-t<=policy.quote_age_seconds:raise BrokerError("stale closing quote")
        proposal=next_preview(sim.plan,sim.snapshot(),products,quotes,now,journal.digest)
        return dict(base,action="exit_preview",phase=sim.phase(),diagnostic=json.loads(decision) if decision else None,preview=proposal)
    except (BrokerError,ValueError,KeyError,TypeError):
        return dict(base,action="exit_latched_waiting_review",phase=sim.phase(),diagnostic=json.loads(decision) if decision else None,preview=None)

class Tests(unittest.TestCase):
    now=1796550000
    def setUp(self):
        self.d=tempfile.TemporaryDirectory();self.addCleanup(self.d.cleanup)
        self.plan=Plan("BTC","071226",(Leg("C",100,1,5),Leg("C",110,-1,2)))
        self.path=pathlib.Path(self.d.name)/"sim.sqlite";self.j=Journal(self.path,self.plan)
        self.ps={}
        for i,l in enumerate(self.plan.legs):
            sym=f"C-BTC-{int(l.strike)}-071226"
            self.ps[sym]=dict(symbol=sym,id=i+1,contract_type="call_options",state="live",trading_status="operational",contract_value=1,tick_size=".1",settlement_time="2026-12-07T12:00:00Z")
    def open(self,long_price=5,short_price=2):
        self.j.append(fill("a","open_fill",0,1,long_price,.1));self.j.append(fill("b","open_fill",1,1,short_price,.1))
    def q(self,bid=5,ask=2,now=None):
        n=self.now if now is None else now
        return {"C-BTC-100-071226":dict(valid_quote=True,bid=bid,ask=round(bid+.1,2),received_at=n,quote_timestamp=n),
                "C-BTC-110-071226":dict(valid_quote=True,bid=round(ask-.1,2),ask=ask,received_at=n,quote_timestamp=n)}
    def run_exit(self,q=None,now=None,**kw):
        return decide(self.j,self.ps,self.q() if q is None else q,self.now if now is None else now,.1,synthetic_metadata_verified=True,**kw)
    def test_monitor(self):
        self.open();self.assertEqual(self.run_exit()["action"],"monitor")
    def test_loss(self):
        self.open();r=self.run_exit(self.q(2,1))
        self.assertIn("loss_threshold",r["diagnostic"]["reasons"]);self.assertEqual(r["preview"]["leg"],1)
        self.assertTrue(r["preview"]["body"]["reduce_only"])
    def test_profit(self):
        self.open();r=self.run_exit(self.q(9,1));self.assertIn("profit_threshold",r["diagnostic"]["reasons"])
    def test_peak_restart(self):
        self.open();p=Policy(profit_fraction=1.)
        self.assertEqual(self.run_exit(self.q(7,2),policy=p)["action"],"monitor")
        self.j=Journal(self.path,self.plan)
        r=self.run_exit(self.q(5,2,self.now+1),now=self.now+1,policy=p)
        self.assertIn("profit_giveback",r["diagnostic"]["reasons"])
    def test_actual_synthetic_price(self):
        self.open(7,2);r=self.run_exit()
        self.assertAlmostEqual(r["diagnostic"]["estimated_net_close_pnl"],-2.3)
    def test_close_order(self):
        self.open();r=self.run_exit(self.q(2,1))
        self.j=Journal(self.path,self.plan);self.assertEqual(self.run_exit(self.q(2,1))["preview"],r["preview"])
        self.j.append(fill("c","close_fill",1,1,1,.1))
        self.assertEqual(self.run_exit(self.q(2,1))["preview"]["leg"],0)
        self.j.append(fill("d","close_fill",0,1,2,.1));self.assertEqual(self.run_exit()["action"],"closed")
    def test_stale(self):
        self.open();qs=self.q();qs[next(iter(qs))]["quote_timestamp"]-=31
        self.assertEqual(self.run_exit(qs)["action"],"unavailable")
    def test_unverified(self):
        self.open();self.assertEqual(decide(self.j,self.ps,self.q(),self.now,.1)["action"],"unavailable")
    def test_incomplete(self):
        self.j.append(fill("a","open_fill",0,1,5,.1))
        self.assertEqual(self.run_exit()["reason"],"entry_incomplete")
    def test_latch_on_wide(self):
        self.open();qs=self.q(2,1);qs["C-BTC-110-071226"]["bid"]=.1
        r=self.run_exit(qs);self.assertEqual(r["action"],"exit_latched_waiting_review")
        self.j=Journal(self.path,self.plan);self.assertEqual(self.run_exit(self.q(2,1))["action"],"exit_preview")
    def test_no_time_reversal(self):
        self.open();self.run_exit()
        with self.assertRaises(ValueError):self.run_exit(self.q(now=self.now-1),now=self.now-1)
    def test_expiry_review(self):
        self.open();r=self.run_exit(now=1900000000);self.assertEqual(r["reason"],"product_or_settlement_review_required")
    def test_near_expiry(self):
        self.open();n=int(datetime.datetime.fromisoformat("2026-12-07T11:30:00+00:00").timestamp())
        r=self.run_exit(self.q(now=n),now=n);self.assertIn("near_expiry",r["diagnostic"]["reasons"])
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    p.error("synthetic only")
