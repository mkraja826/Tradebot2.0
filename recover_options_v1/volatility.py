"""Research-only volatility forecasts and quote-implied surfaces (stdlib)."""
import argparse
import datetime as dt
import json
import math
import statistics
import time
import unittest
import urllib.parse
import urllib.request
import market_data as md

YEAR_HOURS=365*24
BASE="https://cdn-ind.testnet.deltaex.org"
def candles(asset, now):
    end=now//3600*3600
    params=urllib.parse.urlencode(dict(symbol=asset+"USD",resolution="1h",start=end-720*3600,end=end-1))
    with urllib.request.urlopen(BASE+"/v2/history/candles?"+params,timeout=15) as response:
        payload=json.loads(response.read(4*1024*1024))
    if payload.get("success") is not True:
        raise ValueError("history unavailable")
    return returns(payload["result"],end)

def returns(rows,end):
    prices={}
    for r in rows:
        t=int(r["time"]); c=md.number(r["close"])
        if t%3600==0 and t<end and c is not None and c>0:
            if t in prices and prices[t]!=c: raise ValueError("conflicting candle")
            prices[t]=c
    # Latest uninterrupted, fully closed hourly run; never bridge missing candles.
    latest=end-3600
    seq=[]
    while latest in prices:
        seq.append(prices[latest]);latest-=3600
    seq.reverse()
    if len(seq)<169: raise ValueError("less than 168 consecutive hourly returns")
    return [math.log(b/a) for a,b in zip(seq,seq[1:])]

def rv(r,n):
    return math.sqrt(sum(x*x for x in r[-n:])/min(n,len(r))*YEAR_HOURS)

def fit_garch(r):
    # Gaussian quasi-likelihood, zero mean, variance targeting, stationary grid.
    target=max(sum(x*x for x in r)/len(r),1e-12)
    best=None
    for alpha in (.03,.05,.08,.12,.18):
        for beta in (.65,.75,.82,.88,.92,.95):
            if alpha+beta>=.995:continue
            omega=target*(1-alpha-beta);v=target;loss=0
            for x in r:
                loss+=math.log(v)+x*x/v
                v=max(omega+alpha*x*x+beta*v,1e-12)
            if best is None or loss<best[0]:best=(loss,alpha,beta,target,v)
    return best[1:]

def forecast(model,hours):
    a,b,target,v=model
    p=a+b
    # Exact geometric sum for integer hours, fractional final hour.
    n=int(hours);fraction=hours-n
    total=n*target+(v-target)*(1-p**n)/(1-p)
    total+=fraction*(target+(v-target)*p**n)
    return math.sqrt(max(total/hours,0)*YEAR_HOURS)

def expiry(code):
    d=dt.datetime.strptime(code,"%d%m%y")
    return d.replace(hour=12,tzinfo=dt.timezone.utc).timestamp()

def cdf(x):return .5*math.erfc(-x/math.sqrt(2))
def price(s,k,t,v,call):
    d1=(math.log(s/k)+.5*v*v*t)/(v*math.sqrt(t))
    d2=d1-v*math.sqrt(t)
    return s*cdf(d1)-k*cdf(d2) if call else k*cdf(-d2)-s*cdf(-d1)

def implied(s,k,t,p,call):
    if min(s,k,t,p)<=0:return None
    intrinsic=max(0,s-k if call else k-s)
    if not intrinsic<p<(s if call else k):return None
    lo,hi=.00001,8.
    if not price(s,k,t,lo,call)<=p<=price(s,k,t,hi,call):return None
    for _ in range(55):
        mid=(lo+hi)/2
        if price(s,k,t,mid,call)<p:lo=mid
        else:hi=mid
    return (lo+hi)/2

def surface(rows,models,now):
    groups={}
    for r in rows:
        if not r["valid_quote"] or r["relative_spread"]>.20 or not r["spot"] or r["spot"]<=0:continue
        try:hours=(expiry(r["expiry_code"])-now)/3600
        except ValueError:continue
        if hours<2 or hours>90*24:continue
        s,k=r["spot"],r["strike"]
        if k<=0 or abs(math.log(k/s))>.25:continue
        call=r["option_type"]=="call_options"
        # Research benchmark: European spot Black-Scholes, zero carry/rates,
        # assuming USD premium per underlying unit. Not a verified executable price.
        iv=implied(s,k,hours/YEAR_HOURS,(r["bid"]+r["ask"])/2,call)
        if iv is None:continue
        groups.setdefault((r["underlying"],r["expiry_code"]),[]).append((r,iv,hours))
    result=[]
    for (asset,code),items in sorted(groups.items()):
        atm=[iv for r,iv,h in items if abs(math.log(r["strike"]/r["spot"]))<=.025]
        puts=[iv for r,iv,h in items if r["option_type"]=="put_options" and r["delta"] is not None and -.30<=r["delta"]<=-.20]
        calls=[iv for r,iv,h in items if r["option_type"]=="call_options" and r["delta"] is not None and .20<=r["delta"]<=.30]
        hours=items[0][2]
        f=forecast(models[asset],hours) if asset in models else None
        atmiv=statistics.median(atm) if atm else None
        result.append(dict(asset=asset,expiry=code,hours=round(hours,2),quotes=len(items),
            atm_count=len(atm),atm_iv=atmiv,forecast_iv=f,
            iv_minus_forecast=atmiv-f if atmiv is not None and f is not None else None,
            put_minus_call_25d=statistics.median(puts)-statistics.median(calls) if puts and calls else None))
    return result

class Tests(unittest.TestCase):
    def test_iv(self):
        for call in (True,False):
            self.assertAlmostEqual(implied(100,105,.2,price(100,105,.2,.6,call),call),.6)
    def test_invalid(self):self.assertIsNone(implied(100,90,.1,5,True))
    def test_forecast(self):
        m=(.1,.8,.0001,.0001)
        self.assertAlmostEqual(forecast(m,2.5),math.sqrt(.0001*YEAR_HOURS))
    def test_garch(self):
        r=[.002,-.003,.001,-.002]*60
        a,b,t,v=fit_garch(r)
        self.assertLess(a+b,1);self.assertGreater(v,0)
    def test_gaps(self):
        with self.assertRaises(ValueError):returns([],3600)
    def test_expiry(self):
        self.assertEqual(dt.datetime.fromtimestamp(expiry("061226"),dt.timezone.utc).hour,12)
    def test_candles(self):
        end=200*3600
        rows=[{"time":i*3600,"close":100+i} for i in range(200)]
        self.assertEqual(len(returns(rows,end)),199)
        rows.pop(-2)
        with self.assertRaises(ValueError):returns(rows,end)

def main():
    parser=argparse.ArgumentParser();parser.add_argument("--self-test",action="store_true")
    args=parser.parse_args()
    if args.self_test:
        raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    now=int(time.time());models={};history={}
    for asset in ("BTC","ETH"):
        try:
            r=candles(asset,now);models[asset]=fit_garch(r)
            history[asset]=dict(hourly_returns=len(r),rv24=rv(r,24),rv168=rv(r,168),forecast24=forecast(models[asset],24),source="demo perpetual futures proxy")
        except Exception as e:history[asset]={"error":str(e)[:160]}
    rows=md.normalize(md.fetch(),int(time.time()))
    print(json.dumps(dict(history=history,surface=surface(rows,models,now),
        quote_units_verified=False,freshness_verified=False,execution_enabled=False,
        forecast_validated=False),allow_nan=False))
if __name__=="__main__":main()
