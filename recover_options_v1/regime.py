"""Research market regimes from closed hourly public spot candles; no orders."""
import argparse, datetime as dt, json, math, statistics, time, unittest
import urllib.parse, urllib.request
import volatility as vol

def get(url):
    req=urllib.request.Request(url,headers={"Accept":"application/json","User-Agent":"RecoverOptionsV1/1.0"})
    with urllib.request.urlopen(req,timeout=12) as r:
        raw=r.read(4*1024*1024+1)
    if len(raw)>4*1024*1024: raise ValueError("response too large")
    return json.loads(raw)

def spot(asset,end):
    if asset not in ("BTC","ETH"): raise ValueError("unsupported asset")
    rows=[]
    for offset in (720,480,240):
        start=end-offset*3600; stop=start+240*3600
        params=urllib.parse.urlencode(dict(granularity=3600,start=dt.datetime.fromtimestamp(start,dt.timezone.utc).isoformat(),end=dt.datetime.fromtimestamp(stop,dt.timezone.utc).isoformat()))
        data=get("https://api.exchange.coinbase.com/products/"+asset+"-USD/candles?"+params)
        if not isinstance(data,list): raise ValueError("spot source failure")
        rows.extend(dict(time=x[0],close=x[4]) for x in data if start<=x[0]<stop)
    return closed(rows,end)

def delta(asset,end,base):
    p=urllib.parse.urlencode(dict(symbol=asset+"USD",resolution="1h",start=end-720*3600,end=end-1))
    data=get(base+"/v2/history/candles?"+p)
    if data.get("success") is not True:raise ValueError("delta history unavailable")
    return closed(data["result"],end)

def closed(rows,end):
    d={}
    for r in rows:
        t=int(r["time"]);c=float(r["close"])
        if t%3600 or not end-720*3600<=t<end or not math.isfinite(c) or c<=0:continue
        if t in d and d[t]!=c:raise ValueError("conflicting candles")
        d[t]=c
    t=end-3600;seq=[]
    while t in d:
        seq.append((t,d[t]));t-=3600
    if len(seq)<169:raise ValueError("insufficient consecutive closed candles")
    return list(reversed(seq))

def logreturns(p):return [math.log(b/a) for a,b in zip(p,p[1:])]
def ema(p,n):
    value=p[0];a=2/(n+1)
    for x in p[1:]:value+=a*(x-value)
    return value
def classify(seq):
    p=[x[1] for x in seq];r=logreturns(p)
    rv24=vol.rv(r,24);rv168=vol.rv(r,168)
    trend=math.log(p[-1]/p[-25]);weekly=math.log(p[-1]/p[-169])
    path=sum(abs(x) for x in r[-24:]);eff=abs(trend)/path if path else 0
    ratio=rv24/rv168 if rv168 else 1.
    scale=rv168*math.sqrt(24/vol.YEAR_HOURS)
    e20,e50=ema(p,20),ema(p,50)
    high=max(p[-25:-1]);low=min(p[-25:-1])
    if scale>0 and abs(trend)>1.5*scale and eff>=.45 and (p[-1]>high or p[-1]<low):
        regime="breakout_up" if trend>0 else "breakout_down"
    elif scale>0 and abs(trend)>.8*scale and trend*weekly<0 and eff>.35:
        regime="reversal_candidate"
    elif ratio>1.5:regime="volatile"
    elif scale>0 and abs(trend)>.6*scale and eff>.35 and ((trend>0 and e20>e50) or (trend<0 and e20<e50)):
        regime="trend_up" if trend>0 else "trend_down"
    elif ratio<.65:regime="compression"
    elif eff<.25:regime="range"
    else:regime="uncertain"
    return dict(regime=regime,observations=len(p),return24=trend,return168=weekly,
                rv24=rv24,rv168=rv168,vol_ratio=ratio,efficiency=eff,
                ema20=e20,ema50=e50,forecast24=vol.forecast(vol.fit_garch(r),24))

def compare(ref,other):
    a=dict(ref);b=dict(other);ts=sorted(a.keys()&b.keys())
    if len(ts)<169:raise ValueError("insufficient overlap")
    x=[a[t] for t in ts];y=[b[t] for t in ts]
    ra=logreturns(x);rb=logreturns(y)
    corr=statistics.correlation(ra,rb) if statistics.pstdev(ra)>0 and statistics.pstdev(rb)>0 else None
    error=statistics.median(abs(v/u-1) for u,v in zip(x,y))
    v1=vol.rv(ra,168);v2=vol.rv(rb,168)
    ratio=v2/v1 if v1 else None
    consistent=corr is not None and corr>=.85 and error<=.02 and ratio is not None and .7<=ratio<=1.4
    return dict(overlap=len(ts),return_correlation=corr,median_price_gap=error,
                realized_vol_ratio=ratio,consistent=consistent)

class Tests(unittest.TestCase):
    def seq(self,p):return [(i*3600,x) for i,x in enumerate(p)]
    def test_flat(self):self.assertEqual(classify(self.seq([100]*200))["regime"],"range")
    def test_trend(self):
        self.assertEqual(classify(self.seq([100*math.exp(.001*i) for i in range(200)]))["regime"],"breakout_up")
    def test_down(self):
        self.assertEqual(classify(self.seq([100*math.exp(-.001*i) for i in range(200)]))["regime"],"breakout_down")
    def test_match(self):
        x=self.seq([100+i+(i%3) for i in range(200)])
        self.assertTrue(compare(x,x)["consistent"])
    def test_mismatch(self):
        x=self.seq([100+i+(i%3) for i in range(200)])
        y=self.seq([200+i+(i%3) for i in range(200)])
        self.assertFalse(compare(x,y)["consistent"])
    def test_gap(self):
        with self.assertRaises(ValueError):closed([dict(time=0,close=100)],720*3600)
    def test_future(self):
        rows=[dict(time=i*3600,close=100+i) for i in range(201)]
        self.assertEqual(closed(rows,200*3600)[-1][0],199*3600)

def main():
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");a=p.parse_args()
    if a.self_test:
        raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    end=int(time.time())//3600*3600
    for asset in ("BTC","ETH"):
        out={"asset":asset,"research_only":True,"execution_enabled":False,"thresholds_calibrated":False}
        try:
            ref=spot(asset,end);out["spot"]=classify(ref)
            for name,base in (("production_public","https://api.india.delta.exchange"),("demo","https://cdn-ind.testnet.deltaex.org")):
                try:out[name]=compare(ref,delta(asset,end,base))
                except Exception as e:out[name]={"error":str(e)[:160]}
        except Exception as e:out["spot_error"]=str(e)[:160]
        print(json.dumps(out,allow_nan=False))
if __name__=="__main__":main()
