from contextlib import closing
import unittest, tempfile, sqlite3, threading
from pathlib import Path
from dataclasses import replace
from http.server import HTTPServer
from http.client import HTTPConnection
from research.gold_v23 import trade_review as tr, strategy_memory as sm, profit_retention as pr
from research.gold_v23 import arbitration as a, trend_pullback as tp, swing_continuation as sw
from research.gold_v23.market_features import Features, Economics
from research.gold_v23.review_api import ReviewAPI, mount, PREFIX, PAGE
from test_strategy_control import ExistingAPI, Base

class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"learning.sqlite"
        self.scope=dict(account_id="demo-research",environment="delta_india_demo",symbol="XAUTUSD")
        self.f=Features(600,605,100,99,2,99.9,100,prior_atr=2,ema9=99,ema21=98,
            hourly_ema20=105,hourly_ema50=95,mid_direction=1,adx5=30,adx15=30,macd=.5,prior_macd=.2)
        self.e=Economics(.01,.001,10,10000,.2,.1,0)
        self.t=tp.PullbackSetup(1,100,2,105,95,1,30,99,98,99,99,98,100,96,110,"old")
        self.reader=tr.Reviews(self.path,**self.scope)
        with sm.Ledger(self.path,**self.scope): pass
    def put(self,trade_id="t",*,closed=700,exit_price=102,fill=100,peak=104,quotes=True,f=None,x=None,family=tp.FAMILY):
        f=f or self.f;x=x or self.t
        c=a.Candidate(family,f.boundary,x)
        p=a.arbitrate(f,self.e,[c]).selected.plan
        ep=pr.open_episode(trade_id,p,fill=fill,contract_units=self.e.contract_units,
            opened_at=f.as_of,entry_fee_usd=.2,environment="delta_india_demo",symbol="XAUTUSD")
        if quotes:
            ep=pr.observe(ep,pr.Quote(f.as_of+1,98,98.1,.2))
            ep=pr.observe(ep,pr.Quote(f.as_of+2,peak,peak+.1,.2))
        ep=pr.close_episode(ep,pr.ExitFill(closed,exit_price,.3,.1,"sl" if exit_price<100 else "tp"))
        with sm.Ledger(self.path,**self.scope) as db: db.record(ep,c,f)
        return ep
    def report(self,**kw):
        return self.reader.report(**(dict(start=0,end=1000,as_of=1000)|kw))
    def row(self,**kw): return self.report(**kw)["reviews"][0]
    def mutate(self,sql,args=()):
        with closing(sqlite3.connect(self.path)) as db, db: db.execute(sql,args)
    def codes(self,r): return {w["code"] for w in r["warnings"]}
    def test_empty(self):
        r=self.report()
        self.assertEqual((r["status"],r["reviews"],r["next_cursor"]),("no_records",[],None))
        self.assertEqual(r["execution_effect"],"none")
        self.assertFalse(r["broker_verified"])
    def test_financial_and_retention(self):
        ep=self.put()
        r=self.row()
        f=r["financial"];x=r["exit_review"]
        self.assertAlmostEqual(f["recorded_net_usd"],ep.realized_net_usd)
        self.assertAlmostEqual(f["recorded_gross_usd"]-.6,f["recorded_net_usd"])
        self.assertAlmostEqual(f["net_r"],ep.realized_net_usd/ep.initial_risk_usd)
        self.assertAlmostEqual(x["capture_fraction"],ep.realized_net_usd/ep.peak_net_usd)
        self.assertAlmostEqual(x["giveback_usd"],ep.peak_net_usd-ep.realized_net_usd)
        self.assertEqual(r["duration_seconds"],95)
    def test_entry_slippage_and_brackets(self):
        ep=self.put(fill=100.2,peak=111,exit_price=109)
        r=self.row();e=r["entry_quality"]
        self.assertEqual(e["execution_quality"],"adverse_fill")
        self.assertAlmostEqual(e["adverse_slippage_price"],.2)
        self.assertAlmostEqual(e["adverse_slippage_usd"],.2*ep.units)
        self.assertEqual(e["entry_delay_seconds"],5)
        self.assertEqual(e["signal_quality"],"not_available_from_compact_ledger")
        self.assertTrue(r["target_review"]["initial_level_reached_in_recorded_excursion"])
        self.assertFalse(r["target_review"]["exit_at_or_beyond_initial_level"])
        self.assertEqual(r["stop_review"]["adaptive_effectiveness"],"unverified_no_amendment_history")
        self.assertAlmostEqual(r["stop_review"]["mae_to_initial_stop"],ep.mae_usd/((ep.fill-ep.plan.stop)*ep.units))
    def test_short_direction(self):
        self.put()
        # Mirror the persisted price evidence around 100; retain identical dollars.
        self.mutate("UPDATE learning SET side=-1,planned_entry=200-planned_entry,entry_fill=200-entry_fill,exit_fill=200-exit_fill,initial_stop=200-initial_stop,initial_target=200-initial_target")
        r=self.row()
        self.assertEqual(r["side"],"short")
        self.assertEqual(r["entry_quality"]["execution_quality"],"at_plan")
        self.assertEqual(r["warnings"],[])
    def test_loss_feedback_and_negative_capture(self):
        self.put(exit_price=99)
        r=self.row()
        self.assertEqual(r["exit_review"]["loss_classification"],"positive_peak_giveback")
        self.assertLess(r["exit_review"]["capture_fraction"],0)
        self.assertTrue(any("profit-protection" in v for v in r["learning_feedback"]))
    def test_no_quotes(self):
        self.put(quotes=False,exit_price=99)
        r=self.row()
        self.assertIn("no_quote_samples",self.codes(r))
        self.assertIsNone(r["exit_review"]["capture_fraction"])
        self.assertTrue(any("Collect quote" in v for v in r["learning_feedback"]))
    def test_warning_preserves_recorded_net(self):
        ep=self.put()
        self.mutate("UPDATE learning SET net=net+1,gross=gross+2,mfe=0,label='unclassified_loss'")
        r=self.row()
        self.assertEqual(self.codes(r),{"gross_fill_mismatch","net_cost_mismatch","excursion_mismatch","loss_label_mismatch"})
        self.assertAlmostEqual(r["financial"]["recorded_net_usd"],ep.realized_net_usd+1)
        self.assertIsNone(r["exit_review"]["capture_fraction"])
        self.assertIsNone(r["target_review"]["mfe_to_initial_target"])
        self.assertTrue(all(w["severity"]=="warning" for w in r["warnings"]))
    def test_invalid_plan_isolated(self):
        self.put()
        self.mutate("UPDATE learning SET initial_stop=120,setup_identity='broken'")
        r=self.row()
        self.assertIsNone(r["entry_quality"])
        self.assertIsNone(r["stop_review"])
        self.assertIn("invalid_initial_plan",self.codes(r))
        self.assertIn("invalid_setup_identity",self.codes(r))
    def test_invalid_record_pagination(self):
        self.put("a",closed=700);self.put("b",closed=800)
        self.mutate("UPDATE learning SET version='unknown' WHERE trade_id='b'")
        r=self.report(limit=1)
        self.assertEqual(r["skipped_records"],1)
        self.assertEqual(r["reviews"],[])
        self.assertEqual(r["status"],"warnings")
        self.assertEqual(self.report(**r["next_cursor"])["reviews"][0]["trade_id"],"a")
    def test_keyset_same_timestamp(self):
        for name in ("a","b","c"): self.put(name)
        r=self.report(limit=2)
        self.assertEqual([x["trade_id"] for x in r["reviews"]],["c","b"])
        q=self.report(limit=2,**r["next_cursor"])
        self.assertEqual([x["trade_id"] for x in q["reviews"]],["a"])
        self.assertIsNone(q["next_cursor"])
    def test_filters_and_asof(self):
        self.put("a",closed=700);self.put("b",closed=800,exit_price=99)
        self.assertEqual(self.row(outcome="loss")["trade_id"],"b")
        self.assertEqual(self.row(loss_label="positive_peak_giveback")["trade_id"],"b")
        self.assertEqual(self.row(trade_id="a")["trade_id"],"a")
        self.assertEqual(self.row(as_of=700)["trade_id"],"a")
        self.assertEqual(self.report(start=700,end=800)["reviews"][0]["trade_id"],"a")
        self.assertEqual(self.report(regime="range")["reviews"],[])
        self.assertEqual(self.report(family=sw.FAMILY)["reviews"],[])
    def test_all_family_feedback(self):
        self.put()
        self.assertEqual(set(tr.FOCUS),set(pr.OWNERS))
        for family in pr.OWNERS:
            self.mutate("UPDATE learning SET family=?,version=?,setup_identity=?",(family,pr.OWNERS[family],'"old"' if family==tp.FAMILY else '7'))
            self.assertEqual(self.row()["learning_feedback"][0],tr.FOCUS[family])
    def test_readonly_and_scope(self):
        self.put()
        before=self.path.read_bytes()
        self.report()
        self.assertEqual(self.path.read_bytes(),before)
        with self.assertRaises(ValueError): tr.Reviews(self.path,**(self.scope|dict(account_id="other"))).report(start=0,end=1000,as_of=1000)
        with self.assertRaises(ValueError): tr.Reviews(self.path,**(self.scope|dict(environment="live")))
        missing=Path(self.tmp.name)/"missing.sqlite"
        with self.assertRaises(OSError): tr.Reviews(missing,**self.scope).report(start=0,end=1000,as_of=1000)
        self.assertFalse(missing.exists())
    def test_invalid_filters(self):
        for kw in (dict(limit=0),dict(limit=101),dict(outcome="x"),dict(loss_label="x"),dict(before_at=700),dict(trade_id=""),dict(start=-1)):
            with self.assertRaises(ValueError): self.report(**kw)
    def api(self): return ReviewAPI(self.reader,ExistingAPI(),clock=lambda:1000)
    def test_api_readonly(self):
        api=self.api();h=ExistingAPI()
        # Build synthetic headers via the existing fixture contract.
        headers={"X-Test-Owner":"yes","Cookie":"pin=test"}
        url=PREFIX+"?start=0&end=1000"
        with self.assertRaises(PermissionError): api.dispatch("GET",url,{},"127.0.0.1")
        self.assertEqual(api.dispatch("POST",url,headers,"127.0.0.1")[0],405)
        self.assertEqual(api.dispatch("GET",url,headers,"127.0.0.1")[0],200)
        for q in ("&as_of=1001","&outcome=x","&limit=101","&start=1"):
            with self.assertRaises(ValueError): api.dispatch("GET",url+q,headers,"127.0.0.1")
        self.path.unlink()
        code,body=api.dispatch("GET",url,headers,"127.0.0.1")
        self.assertEqual((code,body["severity"],body["execution_effect"]),(503,"warning","none"))
    def test_http_mount(self):
        from research.gold_v23 import position_api as pa,position_intelligence as pi
        auth=ExistingAPI()
        base=pa.mount(Base,pa.PositionAPI(pi.Monitor(lambda:None,**self.scope),auth,clock=lambda:1000))
        srv=HTTPServer(("127.0.0.1",0),mount(base,self.api()))
        thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
        headers={"X-Test-Owner":"yes","Cookie":"pin=test"}
        def req(path,method="GET",h=None):
            con=HTTPConnection("127.0.0.1",srv.server_port,timeout=3)
            try:
                con.request(method,path,headers=headers if h is None else h)
                r=con.getresponse();return r.status,r.read()
            finally: con.close()
        try:
            for path in (PAGE,PAGE+".css",PAGE+".js",PREFIX+"?start=0&end=1000"):
                self.assertEqual(req(path,h={})[0],403)
                self.assertEqual(req(path)[0],200)
            self.assertEqual(req(PREFIX,"POST")[0],405)
            self.assertEqual(req(PAGE,"HEAD")[1],b"")
            self.assertEqual(req("/existing")[1],b"existing route")
            self.assertEqual(req(pa.PAGE)[0],200)
            self.assertEqual(req(PAGE,h=headers|{"Host":"evil.invalid"})[0],403)
        finally:
            srv.shutdown();srv.server_close();thread.join(timeout=3)

    def test_favorable_entry_and_cost_erosion(self):
        self.put(fill=99.9,exit_price=100.01,quotes=False)
        r=self.row()
        self.assertEqual(r["entry_quality"]["execution_quality"],"favorable_fill")
        self.assertLess(r["entry_quality"]["adverse_slippage_usd"],0)
        self.assertEqual(r["exit_review"]["loss_classification"],"cost_erosion")
    def test_foreign_database_readonly(self):
        p=Path(self.tmp.name)/"foreign.sqlite"
        with closing(sqlite3.connect(p)) as db, db: db.execute("CREATE TABLE unrelated(x)")
        before=p.read_bytes()
        with self.assertRaises(ValueError):
            tr.Reviews(p,**self.scope).report(start=0,end=1000,as_of=1000)
        self.assertEqual(p.read_bytes(),before)
