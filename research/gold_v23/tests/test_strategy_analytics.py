from contextlib import closing
import unittest, tempfile, sqlite3, json, threading
from pathlib import Path
from dataclasses import replace
from http.server import HTTPServer
from http.client import HTTPConnection
from research.gold_v23 import strategy_analytics as sa, strategy_memory as sm, profit_retention as pr
from research.gold_v23 import arbitration as a, trend_pullback as tp, swing_continuation as sw
from research.gold_v23.market_features import Features, Economics
from research.gold_v23.analytics_api import AnalyticsAPI, mount, PREFIX, PAGE
from test_strategy_control import ExistingAPI, Base

class AnalyticsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"learning.sqlite"
        self.scope=dict(account_id="demo-research",environment="delta_india_demo",symbol="XAUTUSD")
        self.f=Features(600,605,100,99,2,99.9,100,prior_atr=2,ema9=99,ema21=98,
            hourly_ema20=105,hourly_ema50=95,mid_direction=1,adx5=30,adx15=30,macd=.5,prior_macd=.2)
        self.e=Economics(.01,.001,10,10000,.2,.1,0)
        self.t=tp.PullbackSetup(1,100,2,105,95,1,30,99,98,99,99,98,100,96,110,"old")
        self.s=sw.SwingSetup(1,100,2,99,98,30,.2,.5,99,100,98,95,99.5,97,108,7)
        self.reader=sa.Analytics(self.path,**self.scope)
        with sm.Ledger(self.path,**self.scope): pass
    def episode(self,trade_id="t",*,f=None,x=None,family=None,closed=700,exit_price=102,quote=True,reason="tp"):
        f=f or self.f
        x=x or self.t
        family=family or tp.FAMILY
        c=a.Candidate(family,f.boundary,x)
        p=a.arbitrate(f,self.e,[c]).selected.plan
        ep=pr.open_episode(trade_id,p,fill=p.entry,contract_units=self.e.contract_units,
            opened_at=f.as_of,entry_fee_usd=.2,environment="delta_india_demo",symbol="XAUTUSD")
        if quote:
            ep=pr.observe(ep,pr.Quote(f.as_of+1,98,98.1,.2))
            ep=pr.observe(ep,pr.Quote(f.as_of+2,104,104.1,.2))
        return pr.close_episode(ep,pr.ExitFill(closed,exit_price,.3,.1,reason)),c,f
    def put(self,*args,**kw):
        row=self.episode(*args,**kw)
        with sm.Ledger(self.path,**self.scope) as db: db.record(*row)
        return row[0]
    def report(self,**kw):
        return self.reader.report(**(dict(start=0,end=1000,as_of=1000)|kw))
    def mutate(self,statement,args=()):
        with closing(sqlite3.connect(self.path)) as db, db: db.execute(statement,args)
    def test_empty_distinct_from_zero(self):
        r=self.report()
        self.assertEqual(r["status"],"no_records")
        self.assertEqual(len(r["strategies"]),6)
        self.assertEqual(r["totals"]["trades"],0)
        self.assertIsNone(r["totals"]["net_usd"])
        self.assertIsNone(r["totals"]["win_rate"])
        self.assertEqual(r["execution_effect"],"none")
    def test_aggregate_and_costs(self):
        p=self.put("win")
        q=self.put("loss",exit_price=99,reason="sl")
        t=self.report()["totals"]
        self.assertEqual((t["trades"],t["wins"],t["losses"]), (2,1,1))
        self.assertEqual(t["win_rate"],.5)
        self.assertAlmostEqual(t["net_usd"],p.realized_net_usd+q.realized_net_usd)
        self.assertAlmostEqual(t["fees_usd"],1.)
        self.assertAlmostEqual(t["entry_fees_usd"],.4)
        self.assertAlmostEqual(t["exit_fees_usd"],.6)
        self.assertAlmostEqual(t["funding_usd"],.2)
        self.assertAlmostEqual(t["gross_usd"]-t["fees_usd"]-t["funding_usd"],t["net_usd"])
        self.assertAlmostEqual(t["profit_factor"],p.realized_net_usd/-q.realized_net_usd)
    def test_retention(self):
        p=self.put("win")
        q=self.put("loss",exit_price=99,reason="sl")
        t=self.report()["totals"]
        self.assertAlmostEqual(t["mean_mfe_usd"],(p.mfe_usd+q.mfe_usd)/2)
        self.assertAlmostEqual(t["mean_mae_usd"],(p.mae_usd+q.mae_usd)/2)
        self.assertAlmostEqual(t["capture_fraction"],(p.realized_net_usd+q.realized_net_usd)/(p.peak_net_usd+q.peak_net_usd))
        self.assertAlmostEqual(t["giveback_usd"],p.peak_net_usd-p.realized_net_usd+q.peak_net_usd-q.realized_net_usd)
        self.assertEqual(t["loss_counts"],{"positive_peak_giveback":1})
        self.assertEqual(t["quote_coverage"],1.)
    def test_negative_capture(self):
        self.put(exit_price=99,reason="sl")
        self.assertLess(self.report()["totals"]["capture_fraction"],0)
    def test_undefined_ratios(self):
        self.put(exit_price=99,quote=False,reason="sl")
        r=self.report()
        self.assertIsNone(r["totals"]["capture_fraction"])
        self.assertEqual(r["totals"]["profit_factor"],0)
        self.assertEqual(r["totals"]["quote_coverage"],0)
        self.assertEqual(r["warnings"],[dict(code="no_quote_samples",count=1,severity="warning")])
    def test_profit_factor_no_losses(self):
        self.put()
        t=self.report()["totals"]
        self.assertIsNone(t["profit_factor"])
        self.assertEqual(t["profit_factor_status"],"no_losses")
    def test_strategy_regime_filters(self):
        self.put("trend")
        self.put("mixed",f=replace(self.f,adx15=22),x=replace(self.t,adx15=22,setup_id="new"))
        self.put("swing",x=self.s,family=sw.FAMILY)
        r=self.report()
        self.assertEqual(len(r["regimes"]),3)
        self.assertEqual(self.report(family=tp.FAMILY)["totals"]["trades"],2)
        self.assertEqual(self.report(regime="mixed")["totals"]["trades"],1)
        self.assertEqual(self.report(family=sw.FAMILY,regime="mixed")["status"],"no_records")
        self.assertEqual(sum(v["trades"] for v in r["strategies"]),3)
    def test_half_open_dates_and_as_of(self):
        self.put("first",closed=700)
        self.put("second",closed=800)
        self.put("last",closed=900)
        self.assertEqual(self.report(start=700,end=900)["totals"]["trades"],2)
        self.assertEqual(self.report(as_of=800)["totals"]["trades"],2)
        self.assertEqual(self.report(start=701,end=800)["totals"]["trades"],0)
    def test_ist_daily_buckets(self):
        self.put("day1",closed=66599)
        self.put("day2",closed=66600)
        r=self.report(end=70000,as_of=70000)
        self.assertEqual([x["day_start"] for x in r["daily"]],[-19800,66600])
        self.assertEqual(sum(x["trades"] for x in r["daily"]),2)
    def test_discrepancies_warn_preserve_reported(self):
        ep=self.put()
        self.mutate("UPDATE learning SET net=net+1, gross=gross+2, mfe=0, label='unclassified_loss'")
        r=self.report()
        self.assertEqual(r["status"],"warnings")
        self.assertEqual(r["totals"]["trades"],1)
        self.assertAlmostEqual(r["totals"]["net_usd"],ep.realized_net_usd+1)
        self.assertEqual({x["code"] for x in r["warnings"]},{"gross_fill_mismatch","net_cost_mismatch","excursion_mismatch","loss_label_mismatch"})
        self.assertTrue(all(x["severity"]=="warning" for x in r["warnings"]))
        self.assertEqual(r["execution_effect"],"none")
    def test_invalid_record_excluded_only(self):
        self.put("good")
        self.put("bad")
        self.mutate("UPDATE learning SET version='unknown' WHERE trade_id='bad'")
        r=self.report()
        self.assertEqual(r["skipped_records"],1)
        self.assertEqual(r["totals"]["trades"],1)
        self.assertEqual(r["warnings"],[dict(code="invalid_record_excluded",count=1,severity="warning")])
    def test_read_only_unchanged(self):
        self.put()
        before=self.path.read_bytes()
        self.report()
        self.assertEqual(self.path.read_bytes(),before)
        self.assertFalse(Path(str(self.path)+"-journal").exists())
    def test_missing_no_creation(self):
        p=Path(self.tmp.name)/"missing.sqlite"
        with self.assertRaises(OSError): sa.Analytics(p,**self.scope).report(start=0,end=1000,as_of=1000)
        self.assertFalse(p.exists())
    def test_foreign_and_account_scope(self):
        p=Path(self.tmp.name)/"foreign.sqlite"
        with closing(sqlite3.connect(p)) as db, db: db.execute("CREATE TABLE unrelated(x)")
        before=p.read_bytes()
        for reader in (sa.Analytics(p,**self.scope),sa.Analytics(self.path,**(self.scope|dict(account_id="other")))):
            with self.assertRaises(ValueError): reader.report(start=0,end=1000,as_of=1000)
        self.assertEqual(p.read_bytes(),before)
        for kw in (dict(environment="live"),dict(symbol="BTCUSD")):
            with self.assertRaises(ValueError): sa.Analytics(self.path,**(self.scope|kw))
    def test_invalid_filters(self):
        for kw in (dict(start=-1),dict(end=0),dict(start=1001,end=1002),dict(end=999999),dict(family="other"),dict(regime="other"),dict(start=True)):
            with self.assertRaises(ValueError): self.report(**kw)
    def test_ledger_summary_equivalence(self):
        self.put("a");self.put("b",exit_price=99,reason="sl")
        m=self.report()["totals"]
        with sm.Ledger(self.path,**self.scope) as db: s=db.summaries(as_of=1000)[0]
        for field in ("net_usd","gross_usd","fees_usd","funding_usd","mean_mfe_usd","mean_mae_usd","mean_net_r","profit_factor","capture_fraction","giveback_usd"):
            self.assertAlmostEqual(m[field],getattr(s,field))
    def api(self):
        return AnalyticsAPI(self.reader,ExistingAPI(),clock=lambda:1000)
    def headers(self):
        return {"X-Test-Owner":"yes","Cookie":"pin=test"}
    def test_api_auth_and_read_only(self):
        api=self.api()
        target=PREFIX+"?start=0&end=1000"
        for h in ({},{"X-Test-Owner":"yes"},{"Cookie":"pin=test"}):
            with self.assertRaises(PermissionError): api.dispatch("GET",target,h,"127.0.0.1")
        self.assertEqual(api.dispatch("POST",target,self.headers(),"127.0.0.1")[0],405)
        self.assertEqual(api.dispatch("GET",target,self.headers(),"127.0.0.1")[0],200)
        auth=ExistingAPI();auth.session_authorized=None
        with self.assertRaises(ValueError): AnalyticsAPI(self.reader,auth)
    def test_api_invalid_and_unavailable(self):
        api=self.api()
        for q in ("?start=0","?start=0&start=1&end=1000","?start=0&end=1000&mode=live"):
            with self.assertRaises(ValueError): api.dispatch("GET",PREFIX+q,self.headers(),"127.0.0.1")
        self.path.unlink()
        code,data=api.dispatch("GET",PREFIX+"?start=0&end=1000",self.headers(),"127.0.0.1")
        self.assertEqual(code,503)
        self.assertEqual(data["severity"],"warning")
        self.assertEqual(data["execution_effect"],"none")
        self.assertFalse(self.path.exists())
    def test_http_mount(self):
        api=self.api()
        srv=HTTPServer(("127.0.0.1",0),mount(Base,api))
        thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
        def req(path,method="GET",h=None):
            con=HTTPConnection("127.0.0.1",srv.server_port,timeout=3)
            try:
                con.request(method,path,headers=self.headers() if h is None else h)
                r=con.getresponse();return r.status,r.read()
            finally: con.close()
        try:
            for path in (PAGE,PAGE+".css",PAGE+".js",PREFIX+"?start=0&end=1000"):
                self.assertEqual(req(path,h={})[0],403)
                self.assertEqual(req(path)[0],200)
            self.assertIn(b"Strategy analytics",req(PAGE)[1])
            self.assertEqual(req(PREFIX+"?start=0&end=1000","POST")[0],405)
            self.assertEqual(req("/existing")[1],b"existing route")
            self.assertEqual(req(PAGE,h=self.headers()|{"Host":"evil.invalid"})[0],403)
            self.assertEqual(req(PAGE,"HEAD")[1],b"")
        finally:
            srv.shutdown();srv.server_close();thread.join(timeout=3)

    def test_m19_m20_composed_routes(self):
        from research.gold_v23 import strategy_control as sc, control_api as ca
        registry=sc.Registry(Path(self.tmp.name)/"policy.sqlite",account="demo-research",
            environment="delta_india_demo",symbol="XAUTUSD")
        registry.initialize(initial_modes={k:"shadow" for k in sc.DEFAULTS})
        auth=ExistingAPI()
        control=ca.ControlAPI(registry,auth)
        handler=mount(ca.mount(Base,control),AnalyticsAPI(self.reader,auth,clock=lambda:1000))
        server=HTTPServer(("127.0.0.1",0),handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            for route in (ca.PAGE,ca.PREFIX,PAGE,PREFIX+"?start=0&end=1000","/existing"):
                con=HTTPConnection("127.0.0.1",server.server_port,timeout=3)
                try:
                    con.request("GET",route,headers=self.headers())
                    r=con.getresponse()
                    self.assertEqual(r.status,200)
                    r.read()
                finally: con.close()
            self.assertEqual(registry.snapshot()["revision"],0)
            self.assertEqual(registry.history(),[])
        finally:
            server.shutdown();server.server_close();thread.join(timeout=3)
    def test_breakeven_distinct_from_missing(self):
        ep=self.put()
        self.mutate("UPDATE learning SET net=0,label='breakeven',funding=gross-entry_fee-exit_fee")
        r=self.report()["totals"]
        self.assertEqual((r["trades"],r["wins"],r["losses"],r["breakevens"]),(1,0,0,1))
        self.assertEqual(r["net_usd"],0)
        self.assertEqual(r["win_rate"],0)
        self.assertIsNone(r["profit_factor"])
