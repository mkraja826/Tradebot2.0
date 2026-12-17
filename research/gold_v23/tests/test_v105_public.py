"""Isolated fixtures only. Provider acceptance additionally uses read-only VM samples."""
import json, tempfile, unittest
from datetime import datetime,timezone
from pathlib import Path
from urllib.error import HTTPError
from unittest.mock import patch
from research.gold_v23 import public_feeds as pf, tape_continuity as tc
from research.gold_v23.live_context import PublishedContext
from research.gold_v23.live_tape import Tape
from research.gold_v23.execution_contract import Scope
from research.gold_v23.historical_backtest import Bar
from research.gold_v23.accounting_worker import funding_identity
from research.gold_v23.macro_intelligence import evaluate

class FeedTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source=PublishedContext(Path(folder.name)/"cache.json")
        self.at=1800000000
        self.f=pf.Feeds(self.source,clock=lambda:self.at)
    def test_public_cache_outside_protected_namespace(self):
        from research.gold_v23.operational_entry import MACRO_PATH, DATA_ROOT, STATUS_PATH
        self.assertEqual(MACRO_PATH.parent,STATUS_PATH.parent)
        self.assertNotIn(DATA_ROOT,MACRO_PATH.parents)
        self.assertNotEqual(MACRO_PATH,STATUS_PATH)

    def test_hourly_freshness_and_fallback(self):
        t=self.at
        d={"fx_hour":{"value":[[t-7200,1,t-7199],[t-3600,2,t-3599]],"observed":t},
           "duka":{"value":[[t-3600,1,t-3599],[t,2,t]],"observed":t}}
        self.source.refs["v105"]=d
        self.assertTrue(self.source(t).dxy.source.startswith("Dukascopy"))
        self.assertEqual(evaluate(self.source(t),as_of=t).coverage,.4)
        self.assertIsNone(self.source(t+1801).dxy)
        self.assertIsNone(self.source(t-1).dxy)
    def test_six_base_rates(self):
        x={k:1 for k in pf.WEIGHTS}
        self.assertAlmostEqual(pf.index(x),50.14348112)
        x["EUR"]=.90
        self.assertLess(pf.index(x),50.14348112)
        del x["SEK"]
        with self.assertRaises(KeyError):pf.index(x)
    def test_quota_backoff(self):
        calls=[]
        def reader(url):
            calls.append(url)
            raise HTTPError(url,429,"",{"Retry-After":"600"},None)
        self.f.read=reader
        with self.assertRaises(HTTPError):self.f.request("bls","https://api.bls.gov/")
        with self.assertRaisesRegex(ValueError,"quota"):self.f.request("bls","x")
        self.f.read=lambda url:b"ok"
        self.at+=601
        self.assertEqual(self.f.request("bls","x"),b"ok")
        self.assertEqual(len(calls),1)
    def test_daily_budget_and_restart(self):
        self.f.read=lambda url:b"ok"
        for _ in range(20):
            self.f.request("bls","x")
            self.at+=120
        self.source.refresh(lambda:{"v105":dict(self.f.data,status="ready")})
        f=pf.Feeds(PublishedContext(self.source.path),reader=self.f.read,clock=lambda:self.at)
        with self.assertRaisesRegex(ValueError,"quota"):f.request("bls","x")
        self.at+=86400
        self.assertEqual(f.request("bls","x"),b"ok")
    def test_outage_retains_age_then_recovers(self):
        self.f.poll("nominal",10,lambda:{"date":"2027-01-14"})
        before=self.f.data["nominal"]["observed"]
        self.at+=20
        self.f.poll("nominal",10,lambda:1/0)
        self.assertEqual(self.f.data["nominal"]["observed"],before)
        self.at+=250
        self.f.poll("nominal",10,lambda:{"date":"2027-01-15"})
        self.assertNotIn("error",self.f.data["nominal"])
    def test_no_synthetic_event_consensus(self):
        t=self.at
        e={"eventName":"CPI (Consumer Price Index)","scheduledAt":datetime.fromtimestamp(t,timezone.utc).isoformat(),
           "previous":"0.3","forecast":None,"actual":"0.2","unit":"% m/m"}
        old=pf.calendar(json.dumps({"data":[e]}),t-60,[])
        self.assertIsNone(old[0]["actual"])
        e["forecast"]="1"
        new=pf.calendar(json.dumps([e]),t+1,old)
        self.assertIsNone(new[0]["consensus"])
        self.assertEqual(new[0]["previous"],.3)
        snap,_=pf.snapshot({"calendar":{"observed":t+1,"value":new}},t+1)
        self.assertTrue(evaluate(snap,as_of=t+1).calendar_known)
        self.assertEqual(evaluate(snap,as_of=t+1).coverage,0)
        self.assertIsNone(pf.snapshot({"calendar":{"observed":t+1,"value":new}},t+2000)[0].events)
    def test_missing_historical_bls_values(self):
        rows=[dict(year="2026",period=f"M{i:02}",value=v) for i,v in enumerate(["-","5","6"],1)]
        data=json.dumps(dict(status="REQUEST_SUCCEEDED",Results=dict(series=[dict(seriesID="X",data=rows)])))
        self.assertEqual(pf.bls(data,"X")["previous"],5)
    def test_bond_price_never_used_as_yield(self):
        data={"SHY":{"observed":self.at,"value":{"close_at":self.at,"hourly_pct":.2}}}
        m,d=pf.snapshot(data,self.at)
        self.assertTrue(d["SHY"]["fresh"])
        self.assertIsNone(m.us2y)
        self.assertIsNone(m.us10y)
    def test_uuid(self):
        a="550e8400-e29b-41d4-a716-446655440000"
        self.assertEqual(funding_identity({"uuid":a}),funding_identity({"uuid":a.replace("-","")}))
        self.assertEqual(funding_identity({"id":44}),44)
        for v in ("x","0"*32):
            with self.assertRaises(ValueError):funding_identity({"uuid":v})

class WindowTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path=Path(folder.name)/"v23-tape-test.sqlite"
        self.scope=Scope("12345",777)
        self.tape=Tape(self.path,self.scope)
        self.feed=tc.Recent(self.tape)
        self.bar=Bar(86400,100,102,100,102,3)
    def page(self,*points):
        return dict(success=True,result=[dict(timestamp=(86400+t)*tc.US,price=p,size=1,symbol="XAUTUSD") for t,p in points])
    def test_overlap_multiplicity_restart(self):
        page=self.page((301,103),(200,102),(5,100),(5,100),(-1,99))
        self.assertEqual(self.feed.ingest(page,86702*tc.US),1)
        self.assertEqual(tc.Recent(self.tape).ingest(page,86702*tc.US),0)
        b=self.tape.attach((self.bar,),contract_units=.001)[0]
        self.assertEqual(len(b.prints),3)
        self.assertEqual(b.prints[0],b.prints[1])
        if not hasattr(tc.os,"geteuid"):return
        with patch.object(tc,"PATH",self.path):
            self.assertEqual(tc.supplement((self.bar,),self.scope,.001)[0],b)
    def test_overlap_without_joining_disjoint_pages(self):
        f=self.feed
        f.ingest(self.page((150,102),(5,100),(5,100),(-1,99)),86702*tc.US)
        self.assertEqual(f.ingest(self.page((301,103),(200,102),(90,100)),86702*tc.US),1)
        self.assertEqual(len(self.tape.attach((self.bar,),contract_units=1)[0].prints),3)
        g=tc.Recent(self.tape)
        g.ingest(self.page((150,102),(-1,100)),86702*tc.US)
        self.assertEqual(g.ingest(self.page((301,103),(200,102)),86702*tc.US),0)
    def test_bad_volume_never_accepted(self):
        self.feed.ingest(self.page((301,102),(5,100),(-1,99)),86702*tc.US)
        self.assertIsNone(self.tape.attach((self.bar,),contract_units=1)[0].prints)
        self.assertIsNotNone(tc.estimate((self.bar,)))
        self.assertIsNone(self.bar.prints)
    def test_wrong_market(self):
        page=self.page((301,102),(-1,100))
        page["result"][0]["symbol"]="OTHER"
        with self.assertRaises(ValueError):self.feed.ingest(page,86702*tc.US)
