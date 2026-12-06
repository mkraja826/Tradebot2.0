"""Offline multi-leg broker-preview integration. No order transport."""
import argparse, collections, datetime, hashlib, json, pathlib, tempfile, time, unittest
from demo_broker import BrokerError, number, preview, DemoReadOnly
from execution_sim import Plan, Journal, Simulator, fill, canonical
from strategies import Leg, candidates
import market_data as md

def bindings(plan,products,now):
    plan.validate()
    out=[]
    ids=set();times=set()
    for leg in plan.legs:
        strike=format(number(leg.strike).normalize(),"f")
        symbol=f"{leg.kind}-{plan.asset}-{strike}-{plan.expiry}"
        p=products.get(symbol)
        if not isinstance(p,dict):raise BrokerError("missing contract")
        if number(p.get("contract_value"))!=number(leg.multiplier):raise BrokerError("multiplier mismatch")
        # Use the broker validator for the full product schema.
        preview(p,symbol,"buy",1,p["tick_size"],"ropt-validation",now=now)
        expiry=datetime.datetime.fromisoformat(p["settlement_time"].replace("Z","+00:00")).astimezone(datetime.timezone.utc)
        if expiry.strftime("%d%m%y")!=plan.expiry:raise BrokerError("expiry mismatch")
        if p["id"] in ids:raise BrokerError("duplicate product id")
        ids.add(p["id"]);times.add(expiry.timestamp());out.append((symbol,p))
    if len(times)!=1:raise BrokerError("mixed settlement time")
    return out

def next_preview(plan,state,products,quotes,now,namespace):
    """A deterministic proposal for one leg from synthetic journal state.
    Never treats a preview or a requested quantity as a fill."""
    if not state.get("synthetic") or state.get("execution_enabled") is not False:raise BrokerError("synthetic state required")
    b=bindings(plan,products,now)
    phase=state["phase"]
    if phase in ("active","closed"):return None
    if phase not in ("opening_longs","opening_shorts","closing_shorts","closing_longs"):raise BrokerError("unknown phase")
    if any(len(state[k])!=len(plan.legs) for k in ("opened","closed","remaining")):raise BrokerError("state length mismatch")
    for i,l in enumerate(plan.legs):
        o,c,r=(state[k][i] for k in ("opened","closed","remaining"))
        if any(type(x) is not int for x in (o,c,r)) or not 0<=c<=o<=abs(l.qty) or r!=o-c:raise BrokerError("invalid fill state")
    closing=phase.startswith("closing")
    for i,l in enumerate(plan.legs):
        positive=l.qty>0
        if positive!=(phase in ("opening_longs","closing_longs")):continue
        size=state["remaining"][i] if closing else abs(l.qty)-state["opened"][i]
        if not size:continue
        symbol,p=b[i];q=quotes.get(symbol)
        if not isinstance(q,dict) or q.get("valid_quote") is not True:raise BrokerError("missing two sided quote")
        if not 0<=now-q["received_at"]<=30:raise BrokerError("snapshot age")
        bid,ask=number(q["bid"]),number(q["ask"])
        if not 0<bid<=ask or (ask-bid)*2/(ask+bid)>number(".20"):raise BrokerError("wide or invalid quote")
        buy=positive!=closing
        price=ask if buy else bid
        # Exact price, no market order or price chasing.
        key=hashlib.sha256(canonical([namespace,phase,i,state["receipt_count"],size]).encode()).hexdigest()[:24]
        result=preview(p,symbol,"buy" if buy else "sell",size,price,"ropt-"+key,reduce_only=closing,now=now)
        return dict(**result,leg=i,phase=phase,symbol=symbol,synthetic=True,quote_depth_verified=False,exchange_quote_age_verified=False)
    raise BrokerError("phase inconsistent with remaining quantities")

class Tests(unittest.TestCase):
    now=1796550000
    def setup(self):
        p=Plan("BTC","071226",(Leg("C",60000,2,10,.001),Leg("C",61000,-2,5,.001)))
        products={};quotes={}
        for i,l in enumerate(p.legs):
            s=f"C-BTC-{int(l.strike)}-071226"
            products[s]=dict(symbol=s,id=i+1,contract_type="call_options",state="live",trading_status="operational",contract_value=".001",tick_size=".5",settlement_time="2026-12-07T12:00:00Z")
            quotes[s]=dict(valid_quote=True,bid=10,ask=10.5,received_at=self.now)
        return p,products,quotes
    def propose(self,p,s,ps,qs):
        return next_preview(p,s.snapshot(),ps,qs,self.now,"test")
    def test_long_first(self):
        p,ps,qs=self.setup();s=Simulator(p);a=self.propose(p,s,ps,qs)
        self.assertEqual((a["leg"],a["body"]["side"],a["body"]["size"]),(0,"buy",2))
        self.assertFalse(a["transmission_enabled"])
    def test_partial(self):
        p,ps,qs=self.setup();s=Simulator(p);a=self.propose(p,s,ps,qs);s.apply(fill("1","open_fill",0,1))
        b=self.propose(p,s,ps,qs);self.assertEqual((b["leg"],b["body"]["size"]),(0,1));self.assertNotEqual(a["body"]["client_order_id"],b["body"]["client_order_id"])
    def test_short_after_hedge(self):
        p,ps,qs=self.setup();s=Simulator(p);s.apply(fill("1","open_fill",0,2))
        self.assertEqual(self.propose(p,s,ps,qs)["body"]["side"],"sell")
    def test_close_short_first(self):
        p,ps,qs=self.setup();s=Simulator(p);s.apply(fill("1","open_fill",0,2));s.apply(fill("2","open_fill",1,1));s.apply(dict(id="3",kind="abort"))
        a=self.propose(p,s,ps,qs);self.assertEqual((a["leg"],a["body"]["side"],a["body"]["size"]),(1,"buy",1));self.assertTrue(a["body"]["reduce_only"])
        s.apply(fill("4","close_fill",1,1));self.assertEqual(self.propose(p,s,ps,qs)["leg"],0)
    def test_stale(self):
        p,ps,qs=self.setup();qs[next(iter(qs))]["received_at"]-=31
        with self.assertRaises(BrokerError):self.propose(p,Simulator(p),ps,qs)
    def test_multiplier(self):
        p,ps,qs=self.setup();ps[next(iter(ps))]["contract_value"]="1"
        with self.assertRaises(BrokerError):self.propose(p,Simulator(p),ps,qs)
    def test_restart_id(self):
        p,ps,qs=self.setup()
        with tempfile.TemporaryDirectory() as d:
            path=pathlib.Path(d)/"sim.sqlite";j=Journal(path,p);j.append(fill("1","open_fill",0,1))
            a=next_preview(p,j.recover(),ps,qs,self.now,"test")
            b=next_preview(p,Journal(path,p).recover(),ps,qs,self.now,"test")
            self.assertEqual(a,b)
    def test_strategies(self):
        # Every supported structure through the same sequencing path.
        from strategies import candidates
        rs=[]
        for kind in ("C","P"):
            for strike in (90,94,97,100,103,106,110):
                premium=5 if strike==100 else 3 if strike in (97,103) else 1
                rs.append(dict(valid_quote=True,relative_spread=0.,spot=100.,contract_value=.001,underlying="BTC",expiry_code="071226",strike=float(strike),option_type="call_options" if kind=="C" else "put_options",ask=premium,bid=premium))
        names={c["strategy"] for c in candidates(rs,self.now)}
        self.assertEqual(len(names),8)
        for c in candidates(rs,self.now):
            p=Plan(c["asset"],c["expiry"],tuple(Leg(**l) for l in c["legs"]))
            ps={};qs={}
            for i,l in enumerate(p.legs):
                sym=f"{l.kind}-BTC-{int(l.strike)}-071226"
                ps[sym]=dict(symbol=sym,id=i+1,contract_type="call_options" if l.kind=="C" else "put_options",state="live",trading_status="operational",contract_value=".001",tick_size=".5",settlement_time="2026-12-07T12:00:00Z")
                qs[sym]=dict(valid_quote=True,bid=l.premium,ask=l.premium,received_at=self.now)
            s=Simulator(p)
            for i in range(len(p.legs)):
                a=self.propose(p,s,ps,qs);s.apply(fill(str(i),"open_fill",a["leg"],a["body"]["size"]))
            self.assertEqual(s.phase(),"active")

def public_check():
    # No credentials. Product reads only, using the public GET path.
    rows=md.normalize(md.fetch(),int(time.time()));now=int(time.time())
    cs=list(candidates(rows,now));qs={r["symbol"]:r for r in rows}
    broker=DemoReadOnly(dict(environment="delta-india-demo",account_id="4574"))
    checked=0;errors=collections.Counter()
    for c in cs[:3]:
        try:
            p=Plan(c["asset"],c["expiry"],tuple(Leg(**l) for l in c["legs"]))
            ps={}
            for l in p.legs:
                sym=f"{l.kind}-{p.asset}-{format(number(l.strike).normalize(),'f')}-{p.expiry}"
                ps[sym]=broker.product(sym)
            next_preview(p,Simulator(p).snapshot(),ps,qs,int(time.time()),"public-check")
            checked+=1
        except (BrokerError,ValueError,KeyError,TypeError) as e:errors[str(e)[:100]]+=1
    print(json.dumps(dict(candidates=len(cs),sampled=min(3,len(cs)),preview_validated=checked,errors=dict(errors),execution_enabled=False,actual_fills=False)))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");p.add_argument("--public-check",action="store_true");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if a.public_check:public_check()
    else:p.error("offline previews only")
