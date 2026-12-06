"""Public expired-contract settlement and history coverage audit.
No authenticated API, orders, or executable trade recommendations.
Trade candles are not historical bid/ask quotes.
"""
import argparse
import collections
import datetime as dt
import json
import math
import statistics
import time
import unittest
import urllib.parse
import urllib.request
from market_data import SYMBOL,number

BASE="https://api.india.delta.exchange/v2/"
def request(path,params):
    if path not in ("products","history/candles"):raise ValueError("unsupported public endpoint")
    u=BASE+path+"?"+urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(u,headers={"User-Agent":"RecoverOptionsResearch/1.0","Accept":"application/json"}),timeout=12) as r:
        raw=r.read(8*1024*1024+1)
    if len(raw)>8*1024*1024:raise ValueError("oversize")
    d=json.loads(raw)
    if d.get("success") is not True or not isinstance(d.get("result"),list):raise ValueError("invalid API response")
    return d

def catalog(pages=3):
    if type(pages) is not int or not 1<=pages<=10:raise ValueError("page budget")
    seen=set();cursors=set();rows=[];after=None
    for _ in range(pages):
        p=dict(contract_types="call_options,put_options",states="expired",page_size=100)
        if after:p["after"]=after
        d=request("products",p)
        for r in d["result"]:
            key=r["id"]
            if key in seen:raise ValueError("duplicate catalog product")
            seen.add(key);rows.append(r)
        after=(d.get("meta") or {}).get("after")
        if not after:break
        if after in cursors:raise ValueError("repeated pagination cursor")
        cursors.add(after)
    return rows

def normalized(rows):
    for r in rows:
        symbol=r.get("symbol","")
        m=SYMBOL.fullmatch(symbol)
        if not m:continue
        asset,k,code=m.groups();k=float(k)
        value=number(r.get("settlement_price"));strike=number(r.get("strike_price"))
        multiplier=number(r.get("contract_value"))
        if value is None or value<0 or strike!=k or not multiplier or multiplier<=0 or r.get("notional_type")!="vanilla" or r.get("contract_unit_currency")!=asset:continue
        try:
            stamp=dt.datetime.fromisoformat(r["settlement_time"].replace("Z","+00:00"))
            expected=dt.datetime.strptime(code,"%d%m%y").replace(hour=12,tzinfo=dt.timezone.utc)
        except (ValueError,TypeError,KeyError,AttributeError):continue
        if stamp!=expected or r.get("state")!="expired":continue
        kind=symbol[0]
        yield dict(symbol=symbol,asset=asset,strike=k,kind=kind,settlement=value,expiry=code,
                   timestamp=int(stamp.timestamp()),multiplier=multiplier)

def reconstruct(rows,tolerance=.01):
    """Infer index from positive intrinsic values, cross-check every sampled leg."""
    if not rows:return dict(verified=False,reason="empty")
    if len({(r["asset"],r["timestamp"]) for r in rows})!=1:raise ValueError("mixed group")
    xs=[r["strike"]+(r["settlement"] if r["kind"]=="C" else -r["settlement"]) for r in rows if r["settlement"]>0]
    if len(xs)<2:return dict(verified=False,reason="insufficient_positive_settlements")
    index=statistics.median(xs)
    error=max(abs(r["settlement"]-max(0,index-r["strike"] if r["kind"]=="C" else r["strike"]-index)) for r in rows)
    return dict(verified=index>0 and error<=tolerance,implied_index=index,positive_legs=len(xs),
                sampled_legs=len(rows),max_intrinsic_error=error)

def audit(rows):
    groups=collections.defaultdict(list)
    for r in normalized(rows):groups[(r["asset"],r["expiry"])].append(r)
    return [{"asset":a,"expiry":e,**reconstruct(rs)} for (a,e),rs in sorted(groups.items())],groups

def coverage(r):
    end=r["timestamp"]-3600
    d=request("history/candles",dict(symbol=r["symbol"],resolution="1h",start=end-23*3600,end=r["timestamp"]-1))
    seen=set()
    for x in d["result"]:
        t=x.get("time");p=number(x.get("close"));v=number(x.get("volume"))
        if type(t) is int and end-23*3600<=t<=end and t%3600==0 and p is not None and p>0 and v is not None and v>0:seen.add(t)
    return dict(symbol=r["symbol"],traded_hourly_candles=len(seen),expected_hours=24,
                bid_ask_history_available=False)

class Tests(unittest.TestCase):
    def rows(self):
        return [dict(asset="BTC",timestamp=1,kind=k,strike=s,settlement=v) for k,s,v in [("C",90,10),("P",110,10),("C",110,0),("P",90,0)]]
    def test_reconstruct(self):
        r=reconstruct(self.rows());self.assertTrue(r["verified"]);self.assertEqual(r["implied_index"],100)
    def test_inconsistent(self):
        r=self.rows();r[-1]["settlement"]=2;self.assertFalse(reconstruct(r)["verified"])
    def test_no_positive(self):
        self.assertFalse(reconstruct(self.rows()[2:])["verified"])
    def test_mixed(self):
        r=self.rows();r[-1]["asset"]="ETH"
        with self.assertRaises(ValueError):reconstruct(r)
    def test_page_bound(self):
        with self.assertRaises(ValueError):catalog(11)
    def test_normalize(self):
        r=dict(symbol="C-BTC-100-051226",settlement_price="5",strike_price="100",contract_value="0.001",contract_unit_currency="BTC",notional_type="vanilla",state="expired",settlement_time="2026-12-05T12:00:00Z")
        self.assertEqual(len(list(normalized([r]))),1)
        r["settlement_time"]="2026-12-05T13:00:00Z";self.assertEqual(len(list(normalized([r]))),0)

def main():
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");p.add_argument("--pages",type=int,default=3)
    a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    rows=catalog(a.pages);results,groups=audit(rows);samples=[]
    for asset in ("BTC","ETH"):
        rs=[r for (a,e),g in groups.items() if a==asset for r in g]
        if rs:
            # Deterministic coverage sample, not a selected trading strategy.
            for r in sorted(rs,key=lambda x:x["symbol"])[:2]:
                try:samples.append(coverage(r))
                except Exception as ex:samples.append(dict(symbol=r["symbol"],error=type(ex).__name__))
    print(json.dumps(dict(catalog_rows=len(rows),eligible_rows=sum(map(len,groups.values())),groups=results,
                          candle_coverage=samples,provenance="public_expired_catalog_and_trade_candles",
                          historical_profitability_verified=False,execution_enabled=False),allow_nan=False))
if __name__=="__main__":main()
