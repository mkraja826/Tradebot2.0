"""Research-only multi-leg expiration payoffs, per contract bundle.

Prices assumed USD per underlying unit; contract multiplier and fee assumptions
must be verified before execution. No authenticated endpoints or order logic.
"""
import argparse, dataclasses, json, math, statistics, time, unittest
import market_data as md
import volatility as vol

@dataclasses.dataclass(frozen=True)
class Leg:
    kind:str
    strike:float
    qty:int
    premium:float
    multiplier:float=1.

def validate(legs):
    if not legs: raise ValueError("empty strategy")
    for l in legs:
        if l.kind not in ("C","P") or type(l.qty) is not int or l.qty==0 or not all(math.isfinite(x) and x>0 for x in (l.strike,l.premium,l.multiplier)):
            raise ValueError("invalid leg")
    if len({l.multiplier for l in legs})!=1:raise ValueError("mixed multipliers")

def entry_fees(legs,spot,rate=.0001,cap=.035,gst=.18):
    validate(legs)
    if not all(math.isfinite(x) and x>=0 for x in (spot,rate,cap,gst)) or spot==0:raise ValueError("invalid fee inputs")
    return sum(abs(l.qty)*l.multiplier*min(spot*rate,l.premium*cap)*(1+gst) for l in legs)

def payoff(legs,s,cost=0.):
    return sum(l.qty*l.multiplier*(max(0,s-l.strike) if l.kind=="C" else max(0,l.strike-s))-l.qty*l.multiplier*l.premium for l in legs)-cost

def metrics(legs,cost=0.):
    validate(legs)
    if not math.isfinite(cost) or cost<0:raise ValueError("invalid cost")
    xs=sorted({0.,*(l.strike for l in legs)})
    ys=[payoff(legs,x,cost) for x in xs]
    slope=sum(l.qty*l.multiplier for l in legs if l.kind=="C")
    roots=[]
    for a,b,pa,pb in zip(xs,xs[1:],ys,ys[1:]):
        if abs(pa)<1e-9:roots.append(a)
        if pa*pb<0:roots.append(a+(b-a)*(-pa)/(pb-pa))
    if abs(ys[-1])<1e-9:roots.append(xs[-1])
    if slope and -ys[-1]/slope>0:roots.append(xs[-1]-ys[-1]/slope)
    return dict(max_profit=None if slope>0 else max(ys),max_loss=None if slope<0 else max(0.,-min(ys)),
        breakevens=sorted(set(round(x,8) for x in roots)),unlimited_profit=slope>0,
        unlimited_loss=slope<0,net_entry_cash=-sum(l.qty*l.multiplier*l.premium for l in legs)-cost,
        fee_reserve=cost)

def leg(row,qty):
    if not row["valid_quote"]:raise ValueError("invalid quote")
    return Leg("C" if row["option_type"]=="call_options" else "P",row["strike"],qty,
        row["ask"] if qty>0 else row["bid"],row["contract_value"])

def candidates(rows,now):
    groups={}
    for r in rows:
        if not r["valid_quote"] or r["relative_spread"]>.20 or not r["spot"] or r["spot"]<=0 or not r["contract_value"] or r["contract_value"]<=0:continue
        try:h=(vol.expiry(r["expiry_code"])-now)/3600
        except ValueError:continue
        if not 2<=h<=168:continue
        groups.setdefault((r["underlying"],r["expiry_code"],r["contract_value"]),[]).append(r)
    for (asset,expiry,mult),rs in sorted(groups.items()):
        s=statistics.median(r["spot"] for r in rs)
        if any(abs(r["spot"]/s-1)>.01 for r in rs):continue
        calls={r["strike"]:r for r in rs if r["option_type"]=="call_options"}
        puts={r["strike"]:r for r in rs if r["option_type"]=="put_options"}
        shared=calls.keys()&puts.keys()
        atm=min(shared,key=lambda k:abs(k-s)) if shared else None
        def nearest(d,target,condition):
            k=[x for x in d if condition(x)]
            return min(k,key=lambda x:abs(x-target)) if k else None
        pl=nearest(puts,s*.97,lambda k:k<s)
        ph=nearest(puts,s*.94,lambda k:pl is not None and k<pl)
        cl=nearest(calls,s*1.03,lambda k:k>s)
        ch=nearest(calls,s*1.06,lambda k:cl is not None and k>cl)
        recipes=[]
        def add(name,spec):
            if all(k is not None and k in d for d,k,q in spec):
                ls=[leg(d[k],q) for d,k,q in spec]
                if len(set((l.kind,l.strike) for l in ls))==len(ls):recipes.append((name,ls))
        add("iron_condor",[(puts,ph,1),(puts,pl,-1),(calls,cl,-1),(calls,ch,1)])
        add("bull_put_credit",[(puts,ph,1),(puts,pl,-1)])
        add("bear_call_credit",[(calls,cl,-1),(calls,ch,1)])
        add("bull_call_debit",[(calls,atm,1),(calls,cl,-1)])
        add("bear_put_debit",[(puts,atm,1),(puts,pl,-1)])
        add("long_straddle",[(calls,atm,1),(puts,atm,1)])
        add("long_strangle",[(calls,cl,1),(puts,pl,1)])
        if atm is not None and ph is not None and ch is not None and ph<atm<ch:
            add("iron_butterfly",[(puts,ph,1),(puts,atm,-1),(calls,atm,-1),(calls,ch,1)])
        for name,ls in recipes:
            # Illustrative additional fixed settlement reserve, not exchange billing.
            cost=2*entry_fees(ls,s)
            m=metrics(ls,cost)
            if m["unlimited_loss"]:continue
            if name in ("iron_condor","bull_put_credit","bear_call_credit","iron_butterfly") and m["net_entry_cash"]<=0:continue
            if name in ("bull_call_debit","bear_put_debit","long_straddle","long_strangle") and m["net_entry_cash"]>=0:continue
            if not m["unlimited_profit"] and m["max_profit"]<=0:continue
            yield dict(asset=asset,expiry=expiry,strategy=name,spot=s,legs=[dataclasses.asdict(l) for l in ls],**m,
                       execution_enabled=False,fee_assumptions_verified=False)

def hedged_path(option_marks,spots,deltas,multiplier=1.,hedge_rate=.0005,option_cost=0.):
    """Long option plus dynamically rebalanced linear hedge; no broker calls.
    Inputs are synchronized marks/spot/deltas at each point; final option mark
    must represent exit value. Hedge costs include opening and closing.
    Excludes funding, margin, basis and liquidation; research only.
    """
    if not len(option_marks)==len(spots)==len(deltas) or len(spots)<2:raise ValueError("path shape")
    if not all(math.isfinite(x) for x in [*option_marks,*spots,*deltas,multiplier,hedge_rate,option_cost]) or min(spots)<=0 or min(option_marks)<0 or multiplier<=0 or min(hedge_rate,option_cost)<0 or any(abs(d)>1 for d in deltas):raise ValueError("path input")
    h=-deltas[0]*multiplier
    pnl=(option_marks[-1]-option_marks[0])*multiplier-option_cost-abs(h)*spots[0]*hedge_rate
    for i in range(1,len(spots)):
        pnl+=h*(spots[i]-spots[i-1])
        new=-deltas[i]*multiplier if i<len(spots)-1 else 0.
        pnl-=abs(new-h)*spots[i]*hedge_rate
        h=new
    return pnl

class Tests(unittest.TestCase):
    def test_condor(self):
        ls=[Leg("P",80,1,1),Leg("P",90,-1,3),Leg("C",110,-1,3),Leg("C",120,1,1)]
        m=metrics(ls,1)
        self.assertEqual((m["max_profit"],m["max_loss"],m["breakevens"]),(3,7,[87.,113.]))
    def test_bull_put(self):
        m=metrics([Leg("P",90,1,1),Leg("P",100,-1,4)])
        self.assertEqual((m["max_profit"],m["max_loss"],m["breakevens"]),(3,7,[97.]))
    def test_bear_call(self):
        m=metrics([Leg("C",100,-1,4),Leg("C",110,1,1)])
        self.assertEqual((m["max_profit"],m["max_loss"],m["breakevens"]),(3,7,[103.]))
    def test_debits(self):
        for ls,be in [([Leg("C",100,1,5),Leg("C",110,-1,2)],103),([Leg("P",100,1,5),Leg("P",90,-1,2)],97)]:
            m=metrics(ls);self.assertEqual((m["max_profit"],m["max_loss"],m["breakevens"]),(7,3,[be]))
    def test_straddle(self):
        m=metrics([Leg("C",100,1,5),Leg("P",100,1,5)])
        self.assertEqual((m["unlimited_profit"],m["max_loss"],m["breakevens"]),(True,10,[90.,110.]))
    def test_strangle(self):
        m=metrics([Leg("C",110,1,2),Leg("P",90,1,2)])
        self.assertEqual((m["max_loss"],m["breakevens"]),(4,[86.,114.]))
    def test_butterfly(self):
        m=metrics([Leg("P",90,1,1),Leg("P",100,-1,5),Leg("C",100,-1,5),Leg("C",110,1,1)])
        self.assertEqual((m["max_profit"],m["max_loss"],m["breakevens"]),(8,2,[92.,108.]))
    def test_naked(self):self.assertTrue(metrics([Leg("C",100,-1,5)])["unlimited_loss"])
    def test_multiplier(self):self.assertAlmostEqual(metrics([Leg("C",100,1,5,.001)])["max_loss"],.005)
    def test_fee(self):self.assertAlmostEqual(entry_fees([Leg("C",100,1,1)],100),.0118)
    def test_hedge(self):self.assertAlmostEqual(hedged_path([5,10],[100,110],[.5,.7],hedge_rate=0),0)
    def test_hedge_cost(self):self.assertLess(hedged_path([5,10],[100,110],[.5,.7]),0)
    def test_mixed_multiplier(self):
        with self.assertRaises(ValueError):metrics([Leg("C",100,1,5),Leg("C",110,-1,2,.1)])
    def test_executable_prices(self):
        row={"valid_quote":True,"option_type":"call_options","strike":100,"ask":6,"bid":4,"contract_value":1}
        self.assertEqual((leg(row,1).premium,leg(row,-1).premium),(6,4))

def main():
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    now=int(time.time());rows=md.normalize(md.fetch(),now);out=list(candidates(rows,now))
    counts={}
    for r in out:counts[r["strategy"]]=counts.get(r["strategy"],0)+1
    print(json.dumps(dict(candidates=len(out),counts=counts,assets={a:sum(r["asset"]==a for r in out) for a in ("BTC","ETH")},research_only=True,execution_enabled=False,expected_returns_validated=False,delta_hedging="path calculator only"),allow_nan=False))
if __name__=="__main__":main()
