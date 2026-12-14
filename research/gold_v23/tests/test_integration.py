"""M28 composed lifecycle and authenticated dashboard integration."""
import unittest,tempfile,sqlite3,threading,json
from pathlib import Path
from contextlib import closing
from dataclasses import replace
from http.server import HTTPServer
from http.client import HTTPConnection
from research.gold_v23 import integration as ix,shadow_trading as sh,historical_backtest as bt
from research.gold_v23 import macro_intelligence as mi,strategy_memory as sm
from research.gold_v23 import control_api as ca,analytics_api as aa,position_api as pa,review_api as qa,system_api as sa
from research.gold_v23.contracts import Decision
from test_historical_backtest import config,bar,fixture_bars,FixtureAdapter
from test_independent_strategy_matrix import scenarios,directed
from test_strategy_control import ExistingAPI,Base

class Adapter(FixtureAdapter):
    def __init__(self,case,*,repeat=False):
        super().__init__(case,management=False);self.repeat=repeat
    def features(self,h,c):
        f=self.c.features;b=h[-1]
        return replace(f,boundary=b.end,as_of=b.end,close=b.close,bid=b.close,ask=b.close)
    def signals(self,f,h,c):
        if not self.repeat:
            rows=super().signals(f,h,c)
            return tuple(replace(x,setup=replace(x.setup,as_of=h[-1].end)) if hasattr(x.setup,"as_of") else x for x in rows)
        x=self.c.setup
        if h[-1].end>self.c.features.boundary+300:
            x=replace(x,setup_id="fresh")
        return (bt.Signal(f,x,self.c.regime),)

class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.case=next(scenarios());self.c=config()
    def make(self,case=None,name="test",modes=None,**kw):
        case=case or self.case
        if modes is None:modes={f:"enabled" for f in bt.FAMILIES}
        return ix.Integrated(self.root/("v23-integration-"+name),
            **(dict(account_id="demo-integration",config=self.c,source="synthetic",mode="archive",
                initial_modes=modes,adapter_factory=lambda:Adapter(case))|kw))
    def row(self,s,lane="shared",case=None):
        return next(x for x in s.engines[lane].report()["strategies"] if x["family"]==(case or self.case).module.FAMILY)
    def feed(self,s,rows,macro=None):
        for b in rows:
            r=s.ingest(b,observed_at=b.end,macro=macro)
            self.assertTrue(all(x["status"]=="processed" for x in r["lanes"].values()),r)
        return r
    def test_all_six_bidirectional_owned_lifecycle_and_learning(self):
        for case in scenarios():
            for side in (1,-1):
                c=directed(case,side);name=c.module.FAMILY+str(side)
                with self.subTest(name=name):
                    p,rows=fixture_bars(c)
                    rows=(bar(rows[0].start,c.features.close),)+rows[1:]
                    s=self.make(c,name)
                    self.feed(s,rows[:1])
                    for lane in ix.LANES:
                        row=self.row(s,lane,c)
                        self.assertIsNotNone(row["pending_signal"],s.engines[lane].report()["integration"])
                        sel=row["pending_signal"]["selection"]
                        self.assertGreater(sel["adjusted_score"],0)
                        self.assertLessEqual(sel["risk_budget_usd"],self.c.initial_equity*self.c.risk_fraction)
                    s=self.make(c,name)
                    self.feed(s,rows[1:])
                    for lane in ix.LANES:
                        row=self.row(s,lane,c);self.assertEqual(row["trades"],1)
                        t=row["trade_history"][0]
                        self.assertEqual((t["family"],t["side"]),(c.module.FAMILY,side))
                        with sm.Ledger(s.ledgers[lane],**s.scope) as ledger:
                            record=ledger.trade_record(t["trade_id"],as_of=rows[-1].end)
                            self.assertIsNotNone(record)
                            self.assertAlmostEqual(record["net"],t["net_usd"])
                            self.assertEqual(len(ledger.recover_memory(as_of=rows[-1].end).reviews),1)
                        self.assertEqual(s.sync_learning(lane)["recorded"],0)
    def test_shadow_and_disabled_controls(self):
        p,rows=fixture_bars(self.case)
        f=self.case.module.FAMILY;modes={k:"shadow" for k in bt.FAMILIES}
        s=self.make(modes=modes)
        self.feed(s,rows[:1])
        self.assertIsNone(self.row(s)["pending_signal"])
        self.assertIsNotNone(self.row(s,"independent")["pending_signal"])
        s.registry.change(f,"disabled",80,expected_revision=0,actor="fixture")
        self.feed(s,rows[1:])
        self.assertEqual(self.row(s,"independent")["trades"],0)
        self.assertEqual(self.row(s,"independent")["fill_rejected"],1)
    def test_disable_open_owner_keeps_management(self):
        p,rows=fixture_bars(self.case);t=rows[1].start
        s=self.make()
        self.feed(s,(rows[0],bar(t,p.entry)))
        self.assertEqual(len(s.position_snapshot("shared").positions),1)
        s.registry.change(self.case.module.FAMILY,"disabled",100,expected_revision=0,actor="fixture")
        self.feed(s,(bar(t+300,p.entry,p.target,p.entry,p.target),))
        self.assertEqual(self.row(s)["trades"],1)
        self.assertIsNone(self.row(s)["pending_signal"])
    def test_macro_neutral_or_future_warning(self):
        p,rows=fixture_bars(self.case)
        s=self.make()
        self.feed(s,rows[:1],macro=mi.MacroSnapshot(rows[0].end+300))
        info=s.engines["shared"].report()["integration"]
        self.assertEqual(info["macro"]["direction"],0)
        self.assertTrue(info["selected"])
        self.assertEqual(info["selected"][0]["base_score"],info["selected"][0]["adjusted_score"])
        self.assertTrue(any(k.startswith("macro:") for k in s.engines["shared"].report()["warning_counts"]))
    def test_loss_recovery_after_restart(self):
        p,rows=fixture_bars(self.case);t=rows[1].start;case=self.case
        factory=lambda:Adapter(case,repeat=True)
        s=self.make(adapter_factory=factory)
        self.feed(s,(rows[0],bar(t,p.entry,p.entry,p.stop,p.entry)))
        self.assertEqual(self.row(s)["recovery_repeats"],1)
        self.assertIsNone(self.row(s)["pending_signal"])
        s=self.make(adapter_factory=factory)
        self.feed(s,(bar(t+300,p.entry),))
        pending=self.row(s)["pending_signal"]
        self.assertLess(pending["risk_factor"],1)
        self.assertLessEqual(pending["selection"]["risk_budget_usd"],self.c.initial_equity*self.c.risk_fraction)
        self.feed(s,(bar(t+600,p.entry,p.target,p.entry,p.target),))
        trades=self.row(s)["trade_history"]
        self.assertEqual(len(trades),2)
        self.assertLess(trades[1]["contracts"],trades[0]["contracts"])
    def test_projection_failure_warning_repaired_duplicate(self):
        p,rows=fixture_bars(self.case)
        s=self.make();self.feed(s,rows[:1])
        path=s.ledgers["shared"]
        with closing(sqlite3.connect(path)) as db,db:
            db.execute("CREATE TRIGGER fail BEFORE INSERT ON learning BEGIN SELECT RAISE(ABORT,'fixture'); END")
        r=self.feed(s,rows[1:])
        self.assertTrue(any(w["code"]=="learning_projection_discrepancy" for w in r["warnings"]))
        self.assertEqual(self.row(s)["trades"],1)
        self.assertEqual(s.projection_warning("shared")["code"],"shadow_learning_coverage_mismatch")
        with closing(sqlite3.connect(path)) as db,db:db.execute("DROP TRIGGER fail")
        r=s.ingest(rows[-1],observed_at=rows[-1].end)
        self.assertTrue(all(v["status"]=="duplicate" for v in r["lanes"].values()))
        with sm.Ledger(path,**s.scope) as ledger:
            self.assertEqual(len(ledger.recover_memory(as_of=rows[-1].end).reviews),1)
        self.assertEqual(self.row(s)["trades"],1)
        self.assertIsNone(s.projection_warning("shared"))
    def test_dashboard_lifecycle_auth_and_five_modules(self):
        p,rows=fixture_bars(self.case);t=rows[1].start
        s=self.make();self.feed(s,(rows[0],bar(t,p.entry)))
        now=[t+300]
        h=s.mount(Base,ExistingAPI(),clock=lambda:now[0])
        server=HTTPServer(("127.0.0.1",0),h)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        headers={"X-Test-Owner":"yes","Cookie":"pin=test"}
        def req(path,method="GET",body=None,hs=None):
            c=HTTPConnection("127.0.0.1",server.server_port,timeout=3)
            try:
                c.request(method,path,body=body,headers=headers if hs is None else hs)
                r=c.getresponse();return r.status,r.read()
            finally:c.close()
        try:
            for m in (ca,aa,pa,qa,sa):
                self.assertEqual(req(m.PAGE,hs={})[0],403)
                self.assertEqual(req(m.PAGE)[0],200)
                self.assertEqual(req(m.PAGE+".js")[0],200)
                self.assertEqual(req(m.PAGE+".css")[0],200)
            code,raw=req(pa.PREFIX);self.assertEqual(code,200)
            data=json.loads(raw);self.assertEqual(len(data["positions"]),1)
            self.assertEqual(data["positions"][0]["family"],self.case.module.FAMILY)
            self.assertEqual(data["source"],"isolated_shared_shadow_simulation")
            self.assertFalse(data["broker_verified"])
            self.assertEqual(req(sa.PREFIX)[0],200)
            sys=json.loads(req(sa.PREFIX)[1]);self.assertEqual(len(sys["databases"]),5)
            self.assertEqual(req(ca.PREFIX)[0],200)
            payload=json.dumps(dict(family=self.case.module.FAMILY,mode="disabled",risk_percent=80,expected_revision=0))
            self.assertEqual(req(ca.PREFIX+"/policy","POST",payload,headers|{"Content-Type":"application/json"})[0],403)
            hs=headers|{"Content-Type":"application/json","Origin":"https://dashboard.example.invalid","X-Nexus-Storage-CSRF":"test-csrf"}
            self.assertEqual(req(ca.PREFIX+"/policy","POST",payload,hs)[0],200)
            self.feed(s,(bar(t+300,p.entry,p.target,p.entry,p.target),));now[0]=t+600
            for path in (aa.PREFIX,qa.PREFIX):
                code,raw=req(path+"?start=0&end="+str(now[0]+1));self.assertEqual(code,200,raw)
                self.assertEqual(req(path,"POST")[0],405)
            self.assertEqual(len(json.loads(req(qa.PREFIX+"?start=0&end="+str(now[0]+1))[1])["reviews"]),1)
            self.assertEqual(req("/existing")[1],b"existing route")
        finally:server.shutdown();server.server_close();thread.join(timeout=3)
    def test_shared_arbitration_one_owner_vs_independent(self):
        cases=list(scenarios());case=cases[0];other=cases[1]
        p,rows=fixture_bars(case)
        class A(Adapter):
            def available(self,f,h):return f in (case.module.FAMILY,other.module.FAMILY)
            def signals(self,f,h,c):
                if h[-1].end!=case.features.boundary:return ()
                z=case if f==case.module.FAMILY else other
                return (bt.Signal(f,z.setup,z.regime),)
        s=self.make(adapter_factory=lambda:A(case))
        self.feed(s,rows[:1])
        shared=s.engines["shared"].report()
        independent=s.engines["independent"].report()
        self.assertEqual(sum(x["pending_signal"] is not None for x in shared["strategies"]),1)
        self.assertEqual(sum(x["pending_signal"] is not None for x in independent["strategies"]),2)
        self.assertEqual(len(shared["integration"]["diagnostics"][0]["ranked"]),2)
    def test_session_vwap_mapping_preserves_daily_value(self):
        c=list(scenarios())[-1];f=c.features
        f=replace(f,vwap=f.vwap+10,session_vwaps=((c.setup.range.window,c.setup.vwap),))
        f=replace(f,ask=c.setup.entry,bid=c.setup.entry-c.setup.spread)
        from research.gold_v23.arbitration import consistent,Candidate
        self.assertTrue(f.valid())
        self.assertTrue(consistent(Candidate(c.module.FAMILY,f.boundary,c.setup),f))
        self.assertFalse(consistent(Candidate(c.module.FAMILY,f.boundary,c.setup),replace(f,session_vwaps=())))
    def test_scope_and_legacy_separation(self):
        with self.assertRaises(ValueError):self.make(config=replace(self.c,environment="live"))
        with self.assertRaises(ValueError):ix.Integrated(self.root/"unsafe",account_id="demo",config=self.c,source="x",mode="archive")
        s=self.make()
        with self.assertRaises(ValueError):sh.Shadow(s.engines["shared"].path,account_id=s.account,config=s.config,source=s.source,mode=s.mode)

    def test_non_neutral_macro_affects_actual_allocation(self):
        case=self.case
        p,rows=fixture_bars(case)
        # Use a real epoch-like boundary rather than the small unit fixture.
        shift=7200
        case=replace(case,features=replace(case.features,boundary=case.features.boundary+shift,as_of=case.features.as_of+shift))
        rows=tuple(replace(b,start=b.start+shift) for b in rows)
        t=rows[0].end
        macro=mi.MacroSnapshot(t,dxy=mi.Move(mi.Point(100,t-3600,t-3600),mi.Point(99.75,t,t),"fixture"),events=())
        s=self.make(case)
        self.feed(s,rows[:1],macro=macro)
        info=s.engines["shared"].report()["integration"]
        self.assertGreater(info["macro"]["direction"],0)
        self.assertGreater(info["selected"][0]["adjusted_score"],info["selected"][0]["base_score"])
        self.assertEqual(self.row(s)["pending_signal"]["selection"]["macro_direction"],info["macro"]["direction"])
    def test_pending_risk_reduction_applied_at_fill(self):
        p,rows=fixture_bars(self.case)
        s=self.make()
        self.feed(s,rows[:1])
        prior=self.row(s)["pending_signal"]["plan"]["contracts"]
        s.registry.change(self.case.module.FAMILY,"enabled",25,expected_revision=0,actor="fixture")
        self.feed(s,rows[1:])
        trade=self.row(s)["trade_history"][0]
        self.assertLess(trade["contracts"],prior)
        self.assertEqual(trade["selection"]["revision"],0)
    def test_settings_unavailable_retains_last_policy(self):
        from unittest.mock import patch
        p,rows=fixture_bars(self.case)
        s=self.make();self.feed(s,rows[:1])
        with patch.object(s.registry,"research_inputs",side_effect=sqlite3.OperationalError("fixture")):
            r=self.feed(s,rows[1:])
        self.assertTrue(any(w["code"]=="strategy_settings_unavailable" for w in r["warnings"]))
        self.assertEqual(self.row(s)["trades"],1)
    def test_retention_overlay_in_shared_lane(self):
        p,rows=fixture_bars(self.case);t=rows[1].start
        s=self.make()
        self.feed(s,(rows[0],bar(t,p.entry),bar(t+300,p.entry,p.entry+7,p.entry,p.entry+7)))
        row=self.row(s);self.assertEqual(row["retention_updates"],1)
        stop=row["open_position"]["position"]["current_stop"]
        self.assertGreater(stop,p.entry)
        self.feed(s,(bar(t+600,p.entry+7,p.entry+7,stop,stop),))
        self.assertGreater(self.row(s)["trade_history"][0]["net_usd"],0)
        self.assertEqual(self.row(s)["trade_history"][0]["amendments"][0][-1],"shadow_profit_retention")
    def test_partial_lane_failure_retries_without_duplicate_trade(self):
        p,rows=fixture_bars(self.case)
        s=self.make();self.feed(s,rows[:1])
        with closing(sqlite3.connect(s.engines["shared"].path)) as db,db:
            db.execute("CREATE TRIGGER fail BEFORE INSERT ON trades BEGIN SELECT RAISE(ABORT,'fixture'); END")
        r=s.ingest(rows[1],observed_at=rows[1].end)
        self.assertEqual(r["lanes"]["shared"]["status"],"not_processed")
        self.assertEqual(r["lanes"]["independent"]["status"],"processed")
        with closing(sqlite3.connect(s.engines["shared"].path)) as db,db:db.execute("DROP TRIGGER fail")
        r=s.ingest(rows[1],observed_at=rows[1].end)
        self.assertEqual(r["lanes"]["shared"]["status"],"processed")
        self.assertEqual(r["lanes"]["independent"]["status"],"duplicate")
        for lane in ix.LANES:self.assertEqual(self.row(s,lane)["trades"],1)
    def test_shared_equity_and_no_cross_lane_double_count(self):
        p,rows=fixture_bars(self.case);s=self.make();self.feed(s,rows)
        r=s.engines["shared"].report();t=self.row(s)["trade_history"][0]
        self.assertAlmostEqual(r["integration"]["shared_equity_usd"],self.c.initial_equity+t["net_usd"])
        self.assertEqual(r["integration"]["capital_model"],"single_shared_portfolio")
        for lane in ix.LANES:
            with sm.Ledger(s.ledgers[lane],**s.scope) as ledger:
                self.assertEqual(len(ledger.recover_memory(as_of=rows[-1].end).reviews),1)
