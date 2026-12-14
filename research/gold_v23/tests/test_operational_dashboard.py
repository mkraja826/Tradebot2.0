"""Existing owner/PIN/CSRF boundary with the actual operational handlers."""
import unittest,threading,json,time
from http.server import ThreadingHTTPServer
from http.client import HTTPConnection
from contextlib import closing
from research.gold_v23 import operational_projection as projection
import test_operational_binding as binding
from test_strategy_control import ExistingAPI,Base

class DashboardTests(unittest.TestCase):
    setUp=binding.BindingTests.setUp
    def server(self):
        h=projection.mount_dashboard(Base,self.j,self.registry,ExistingAPI(),allowed_hosts=("dashboard.example.invalid",),clock=lambda:self.b.now)
        server=ThreadingHTTPServer(("127.0.0.1",0),h)
        t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
        self.addCleanup(lambda:(server.shutdown(),server.server_close(),t.join(timeout=3)))
        return server
    def request(self,server,path,method="GET",headers=None,body=None):
        c=HTTPConnection("127.0.0.1",server.server_port,timeout=3)
        try:
            c.request(method,path,body=body,headers=headers or {});r=c.getresponse();return r.status,r.read(),dict(r.getheaders())
        finally:c.close()
    def auth(self):return {"X-Test-Owner":"yes","Cookie":"pin=test"}
    def test_page_assets_api_all_require_existing_owner_and_pin(self):
        s=self.server()
        for path in (projection.PAGE,projection.PAGE+".js",projection.PAGE+".css",projection.PREFIX+"?start=0&end="+str(self.b.now+1),"/api/gold/v23/strategies"):
            for h in ({},{"X-Test-Owner":"yes"},{"Cookie":"pin=test"}):self.assertEqual(self.request(s,path,headers=h)[0],403)
            self.assertEqual(self.request(s,path,headers=self.auth())[0],200)
        self.assertEqual(self.request(s,projection.PAGE,method="POST",headers=self.auth())[0],405)
        self.assertEqual(self.request(s,"/existing",headers={})[1],b"existing route")
    def test_saved_control_has_origin_csrf_cas_and_unchanged_risk(self):
        s=self.server();path="/api/gold/v23/strategies/policy";family="mark_vwap_mean_reversion"
        policy=self.registry.snapshot();risk=policy["settings"][family]["risk_percent"]
        body=json.dumps(dict(family=family,mode="shadow",risk_percent=risk,expected_revision=0))
        h=self.auth()|{"Content-Type":"application/json"}
        self.assertEqual(self.request(s,path,"POST",h,body)[0],403)
        h|={"Origin":"https://dashboard.example.invalid","X-Nexus-Storage-CSRF":"test-csrf"}
        status,data,_=self.request(s,path,"POST",h,body)
        self.assertEqual(status,200,data);self.assertTrue(json.loads(data)["confirmed"])
        self.assertEqual(self.registry.snapshot()["settings"][family]["risk_percent"],risk)
        self.assertEqual(self.request(s,path,"POST",h,body)[0],409)
    def test_fresh_runtime_and_proposals_are_not_fabricated_execution(self):
        with closing(self.j.connect()) as db,db:
            state=self.j.state(db);state["runtime_status"]=dict(version="gold-v23-operational.1",observed_at=self.b.now,execution_enabled=False)
            self.j.save(db,state)
        r=projection.report(self.j,start=0,end=self.b.now+1,as_of=self.b.now)
        self.assertTrue(r["runtime_connected"]);self.assertFalse(r["runtime"]["execution_enabled"])
        self.assertFalse(r["movements"]);self.assertTrue(all(s["net_usd"] is None for s in r["strategies"]))
        self.assertFalse(projection.report(self.j,start=0,end=self.b.now+100,as_of=self.b.now+100)["runtime_connected"])
    def test_foreign_host_and_account_are_rejected(self):
        s=self.server()
        self.assertEqual(self.request(s,projection.PAGE,headers=self.auth()|{"Host":"attacker.invalid"})[0],403)
        self.registry.account="999"
        with self.assertRaises(ValueError):projection.mount_dashboard(Base,self.j,self.registry,ExistingAPI())

    def test_dashboard_execution_view_is_sqlite_read_only(self):
        import sqlite3
        view=projection.ReadOnlyJournal(self.j.path,self.scope);before=self.j.path.read_bytes()
        with closing(view.connect()) as db:
            with self.assertRaises(sqlite3.OperationalError):db.execute("UPDATE state SET payload='{}'")
        r=projection.report(view,start=0,end=self.b.now+1,as_of=self.b.now)
        self.assertEqual(len(r['strategies']),6);self.assertEqual(self.j.path.read_bytes(),before)
