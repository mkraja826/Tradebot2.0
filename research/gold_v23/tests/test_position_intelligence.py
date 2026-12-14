import unittest, threading, tempfile
from dataclasses import replace
from pathlib import Path
from http.server import HTTPServer
from http.client import HTTPConnection
from research.gold_v23 import position_intelligence as pi, profit_retention as pr
from research.gold_v23.contracts import EntryPlan, Decision
from research.gold_v23.arbitration import FAMILIES
from research.gold_v23.position_api import PositionAPI, mount, PREFIX, PAGE
from test_strategy_control import ExistingAPI, Base

class PositionTests(unittest.TestCase):
    def setUp(self):
        self.family=FAMILIES[0]
        self.version=pr.OWNERS[self.family]
        self.scope=dict(account_id="demo-research",environment="delta_india_demo",symbol="XAUTUSD")
        self.p=EntryPlan(self.family,self.version,1,100,95,120,2,1000,5.4,19.6,.4)
        self.ep=pr.open_episode("trade-1",self.p,fill=100,contract_units=.001,opened_at=605,
            entry_fee_usd=.2,environment="delta_india_demo",symbol="XAUTUSD")
        self.ep=pr.observe(self.ep,pr.Quote(610,98,98.1,.2))
        self.ep=pr.observe(self.ep,pr.Quote(620,112,112.1,.2))
        self.ep=pr.observe(self.ep,pr.Quote(630,110,110.1,.3,.1))
        self.entry=pi.EntryEvidence(600,"setup-1","trend",7500,7800,6.,.2)
        self.amend=pi.Amendment(625,self.family,self.version,"stop",95,105,"trail","observed","order-1")
        self.proposal=pi.Amendment(630,self.family,self.version,"target",120,125,"extend","proposed")
        self.exit=pi.ExitEvidence(630,self.family,self.version,Decision("update_target","extend",target=125))
        self.x=pi.OpenPosition(self.ep,self.entry,1000,110.05,105,120,(self.amend,self.proposal),self.exit)
    def snap(self,positions=None,**kw):
        return pi.Snapshot(**(self.scope|dict(observed_at=635,positions=(self.x,) if positions is None else positions,
            source="fixture",complete=True)|kw))
    def report(self,snap=None,now=635):
        return pi.Monitor(lambda: self.snap() if snap is None else snap,**self.scope).report(as_of=now)
    def row(self,x=None):
        return self.report(self.snap((x or self.x,)))["positions"][0]
    def codes(self,row):
        return {w["code"] for w in row["warnings"]}
    def test_happy_path(self):
        r=self.report()
        self.assertEqual(r["status"],"positions_observed")
        self.assertEqual(r["execution_effect"],"none")
        self.assertFalse(r["broker_verified"])
        self.assertFalse(r["runtime_connected"])
        x=r["positions"][0]
        self.assertEqual((x["family"],x["version"],x["side"]),(self.family,self.version,"long"))
        self.assertEqual(x["warnings"],[])
        self.assertEqual(x["entry"]["adjusted_score"],7800)
        self.assertEqual(x["initial_stop"],95)
        self.assertEqual(x["current_stop"],105)
        self.assertEqual(x["current_target"],120)
        self.assertEqual(x["amendments"][1]["state"],"proposed")
        self.assertEqual(x["exit_intelligence"]["state"],"advisory_only")
    def test_net_and_retention(self):
        m=self.row()["pnl"]
        self.assertAlmostEqual(m["gross_usd"],10)
        self.assertAlmostEqual(m["net_usd"],9.4)
        self.assertAlmostEqual(m["peak_net_usd"],11.6)
        self.assertAlmostEqual(m["giveback_usd"],2.2)
        self.assertAlmostEqual(m["capture_fraction"],9.4/11.6)
        self.assertEqual((m["mfe_usd"],m["mae_usd"],m["samples"]),(12,2,3))
        self.assertEqual(m["quote_side"],"bid")
    def test_short_ask_and_signed_funding(self):
        p=replace(self.p,side=-1,stop=105,target=80)
        ep=pr.open_episode("short",p,fill=100,contract_units=.001,opened_at=605,
             entry_fee_usd=.2,environment="delta_india_demo",symbol="XAUTUSD")
        ep=pr.observe(ep,pr.Quote(630,89.9,90,.3,-.1))
        row=self.row(replace(self.x,episode=ep,mark=89.95,current_stop=105,current_target=80,amendments=(),exit_evidence=None))
        self.assertEqual(row["pnl"]["quote_side"],"ask")
        self.assertAlmostEqual(row["pnl"]["net_usd"],9.6)
    def test_all_six_owners(self):
        for family in FAMILIES:
            p=replace(self.p,family=family,version=pr.OWNERS[family])
            ep=replace(self.ep,plan=p)
            r=self.row(replace(self.x,episode=ep,amendments=(),current_stop=95,exit_evidence=None))
            self.assertEqual(r["family"],family)
            self.assertEqual(r["retention_policy"]["activation_r"],pr.POLICIES[family].activation_r)
    def test_flat_vs_missing(self):
        self.assertEqual(self.report(self.snap(()))["status"],"flat_reported")
        r=self.report(self.snap((),complete=False))
        self.assertEqual(r["status"],"warnings")
        self.assertIn("incomplete_position_snapshot",self.codes(r))
        with self.assertRaises(ValueError):
            pi.Monitor(lambda:None,**self.scope).report(as_of=635)
    def test_stale_snapshot_and_quote(self):
        self.assertIn("stale_position_snapshot",self.codes(self.report(now=700)))
        r=self.report(self.snap(observed_at=700),now=700)["positions"][0]
        self.assertIn("stale_quote",self.codes(r))
        self.assertIn("stale_exit_intelligence",self.codes(r))
    def test_scope_and_future(self):
        for s in (self.snap(account_id="different"),self.snap(symbol="BTCUSD"),self.snap(environment="live"),self.snap(observed_at=636)):
            with self.assertRaises(ValueError): self.report(s)
        with self.assertRaises(ValueError): pi.Monitor(lambda:None,**(self.scope|dict(environment="live")))
    def test_quantity_mismatch(self):
        row=self.row(replace(self.x,reported_contracts=500))
        self.assertIn("quantity_mismatch",self.codes(row))
        self.assertIn("pnl_fixed_quantity_model_only",self.codes(row))
        self.assertAlmostEqual(row["pnl"]["net_usd"],9.4)
    def test_no_samples(self):
        ep=pr.open_episode("new",self.p,fill=100,contract_units=.001,opened_at=605,
            entry_fee_usd=.2,environment="delta_india_demo",symbol="XAUTUSD")
        row=self.row(replace(self.x,episode=ep))
        self.assertIsNone(row["pnl"])
        self.assertIn("no_quote_samples",self.codes(row))
    def test_pnl_inconsistent_not_fabricated(self):
        row=self.row(replace(self.x,episode=replace(self.ep,current_net_usd=999)))
        self.assertIsNone(row["pnl"])
        self.assertIn("profit_evidence_mismatch",self.codes(row))
    def test_missing_fields(self):
        row=self.row(replace(self.x,entry=None,reported_contracts=None,mark=None,current_stop=None,current_target=None,exit_evidence=None))
        self.assertIsNone(row["entry"])
        self.assertIsNone(row["current_stop"])
        self.assertIn("bracket_missing_or_invalid",self.codes(row))
        self.assertIn("entry_intelligence_missing_or_invalid",self.codes(row))
    def test_amendments_not_orders(self):
        row=self.row(replace(self.x,current_target=125))
        self.assertIn("target_history_mismatch",self.codes(row))
        self.assertEqual(row["current_target"],125)
        self.assertEqual(row["amendments"][1]["state"],"proposed")
    def test_history_mismatch_and_loosen(self):
        a=replace(self.amend,old_price=96,new_price=94)
        row=self.row(replace(self.x,current_stop=94,amendments=(a,)))
        self.assertTrue({"observed_stop_loosened","amendment_chain_mismatch"}<=self.codes(row))
    def test_bad_history_isolated(self):
        bad=replace(self.amend,reference=None)
        row=self.row(replace(self.x,amendments=(bad,self.amend,self.amend,self.proposal)))
        self.assertEqual(len(row["amendments"]),2)
        self.assertTrue({"invalid_amendment","duplicate_amendment_reference"}<=self.codes(row))
    def test_bracket_crossed_warning(self):
        row=self.row(replace(self.x,mark=121))
        self.assertIn("mark_outside_reported_bracket",self.codes(row))
    def test_exit_owner_validation(self):
        for ex in (replace(self.exit,family=FAMILIES[1]),replace(self.exit,timestamp=700),
                   replace(self.exit,decision=Decision("update_stop","bad",stop=None))):
            row=self.row(replace(self.x,exit_evidence=ex))
            self.assertIsNone(row["exit_intelligence"])
            self.assertIn("invalid_exit_intelligence",self.codes(row))
    def test_invalid_position_and_duplicate(self):
        r=self.report(self.snap((replace(self.x,episode=replace(self.ep,closed=True)),self.x,self.x)))
        self.assertEqual(len(r["positions"]),1)
        self.assertTrue({"invalid_position_excluded","duplicate_trade_identity"}<=self.codes(r))
        self.assertEqual(r["status"],"warnings")
    def test_multiple_positions_warning(self):
        r=self.report(self.snap((self.x,replace(self.x,episode=replace(self.ep,trade_id="other")))))
        self.assertEqual(len(r["positions"]),2)
        self.assertIn("multiple_reported_positions",self.codes(r))
    def headers(self):
        return {"X-Test-Owner":"yes","Cookie":"pin=test"}
    def api(self,provider=None):
        return PositionAPI(pi.Monitor(provider or self.snap,**self.scope),ExistingAPI(),clock=lambda:635)
    def test_auth_read_only_and_missing(self):
        api=self.api()
        for h in ({},{"X-Test-Owner":"yes"},{"Cookie":"pin=test"}):
            with self.assertRaises(PermissionError): api.dispatch("GET",PREFIX,h,"127.0.0.1")
        self.assertEqual(api.dispatch("POST",PREFIX,self.headers(),"127.0.0.1")[0],405)
        self.assertEqual(api.dispatch("GET",PREFIX,self.headers(),"127.0.0.1")[0],200)
        with self.assertRaises(ValueError): api.dispatch("GET",PREFIX+"?account=other",self.headers(),"127.0.0.1")
        code,body=self.api(lambda:None).dispatch("GET",PREFIX,self.headers(),"127.0.0.1")
        self.assertEqual((code,body["severity"],body["execution_effect"]),(503,"warning","none"))
    def test_http_routes(self):
        server=HTTPServer(("127.0.0.1",0),mount(Base,self.api()))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        def req(path,method="GET",h=None):
            con=HTTPConnection("127.0.0.1",server.server_port,timeout=3)
            try:
                con.request(method,path,headers=self.headers() if h is None else h)
                r=con.getresponse();return r.status,r.read()
            finally: con.close()
        try:
            for path in (PAGE,PAGE+".js",PAGE+".css",PREFIX):
                self.assertEqual(req(path,h={})[0],403)
                self.assertEqual(req(path)[0],200)
            self.assertEqual(req(PREFIX,"POST")[0],405)
            self.assertEqual(req(PAGE,"HEAD")[1],b"")
            self.assertEqual(req("/existing")[1],b"existing route")
            self.assertEqual(req(PAGE,h=self.headers()|{"Host":"evil.invalid"})[0],403)
        finally:
            server.shutdown();server.server_close();thread.join(timeout=3)
    def test_composed_routes(self):
        from research.gold_v23 import strategy_control as sc,control_api as ca,analytics_api as aa,strategy_analytics as sa,strategy_memory as sm
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            reg=sc.Registry(p/"policy.sqlite",account=self.scope["account_id"],environment="delta_india_demo",symbol="XAUTUSD")
            reg.initialize(initial_modes={k:"shadow" for k in sc.DEFAULTS})
            with sm.Ledger(p/"learning.sqlite",**self.scope): pass
            auth=ExistingAPI()
            h=ca.mount(Base,ca.ControlAPI(reg,auth))
            h=aa.mount(h,aa.AnalyticsAPI(sa.Analytics(p/"learning.sqlite",**self.scope),auth,clock=lambda:635))
            h=mount(h,self.api())
            server=HTTPServer(("127.0.0.1",0),h)
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                for route in (ca.PREFIX,aa.PREFIX+"?start=0&end=635",PREFIX,PAGE,ca.PAGE,aa.PAGE):
                    con=HTTPConnection("127.0.0.1",server.server_port,timeout=3)
                    try:
                        con.request("GET",route,headers=self.headers())
                        r=con.getresponse();self.assertEqual(r.status,200);r.read()
                    finally: con.close()
                self.assertEqual(reg.snapshot()["revision"],0)
                self.assertEqual(reg.history(),[])
            finally:
                server.shutdown();server.server_close();thread.join(timeout=3)

