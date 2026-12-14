from contextlib import closing
import tempfile, unittest, sqlite3, json, threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
from http.client import HTTPConnection
from research.gold_v23.strategy_control import Registry, DEFAULTS, Invalid, Conflict
from research.gold_v23.control_api import ControlAPI, mount, PREFIX, PAGE

FAMILY=next(iter(DEFAULTS))
class Maintenance:
    owner_email="test-owner@example.invalid"
    csrf="test-csrf"
    def authorize(self,h):
        return h.get("Origin")=="https://dashboard.example.invalid" and h.get("X-Nexus-Storage-CSRF")==self.csrf
class ExistingAPI:
    maintenance=Maintenance()
    def session_authorized(self,h):
        return h.get("Cookie")=="pin=test"
    def authorize(self,h,peer):
        if h.get("X-Test-Owner")!="yes" or not self.session_authorized(h):
            raise PermissionError("existing_auth_required")
        return "test-subject"
class Base(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def _headers(self,n,mime,code=200):
        self.send_response(code)
        self.send_header("Content-Type",mime)
        self.send_header("Content-Length",str(n))
        self.send_header("Cache-Control","no-store")
        self.end_headers()
    def do_GET(self):
        b=b"existing route"
        self._headers(len(b),"text/plain")
        self.wfile.write(b)
    def do_HEAD(self): self._headers(0,"text/plain")
    def do_POST(self): self._headers(0,"text/plain",404)

class ControlTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"v23.sqlite"
        self.scope=dict(account="research-demo",environment="delta_india_demo",symbol="XAUTUSD")
        self.r=Registry(self.path,**self.scope)
        self.modes={k:"shadow" for k in DEFAULTS}
        self.r.initialize(initial_modes=self.modes)
        self.auth=ExistingAPI()
        self.api=ControlAPI(self.r,self.auth)
        self.headers={"X-Test-Owner":"yes","Cookie":"pin=test","Origin":"https://dashboard.example.invalid","X-Nexus-Storage-CSRF":"test-csrf"}
    def change(self,**kw):
        return self.r.change(**dict(family=FAMILY,mode="enabled",risk_percent=80,expected_revision=0,actor="test-owner",**{})|kw)
    def payload(self,**kw):
        return dict(family=FAMILY,mode="enabled",risk_percent=80,expected_revision=0)|kw
    def call(self,method="GET",path=PREFIX,headers=None,payload=None):
        return self.api.dispatch(method,path,self.headers if headers is None else headers,"127.0.0.1",payload)
    def test_six_and_defaults(self):
        x=self.r.snapshot()
        self.assertEqual(len(x["settings"]),6)
        self.assertEqual({k:v["risk_percent"] for k,v in x["settings"].items()},DEFAULTS)
        self.assertEqual(x["revision"],0)
    def test_all_modes_and_isolation(self):
        for i,mode in enumerate(("enabled","disabled","shadow")):
            p=self.change(mode=mode,expected_revision=i)
            self.assertEqual(p["settings"][FAMILY]["mode"],mode)
            self.assertTrue(all(v["mode"]=="shadow" for k,v in p["settings"].items() if k!=FAMILY))
    def test_persistent_settings(self):
        p=self.change()
        self.assertEqual(Registry(self.path,**self.scope).snapshot(),p)
        rev,modes,weights=self.r.research_inputs()
        self.assertEqual((rev,modes[FAMILY],dict(weights)[FAMILY]),(1,"enabled",.8))
    def test_noop_and_audit(self):
        self.change()
        self.change(expected_revision=1)
        self.assertEqual(self.r.snapshot()["revision"],1)
        x=self.r.history()[0]
        self.assertEqual((x["old_mode"],x["new_mode"],x["old_risk"],x["new_risk"]),("shadow","enabled",100,80))
        self.assertEqual(x["actor"],"test-owner")
    def test_conflict_no_overwrite(self):
        self.change()
        with self.assertRaises(Conflict): self.change(mode="disabled")
        self.assertEqual(len(self.r.history()),1)
        self.assertEqual(self.r.snapshot()["settings"][FAMILY]["mode"],"enabled")
    def test_history_paging(self):
        for i in range(4): self.change(mode="enabled" if i%2==0 else "shadow",expected_revision=i)
        self.assertEqual([r["revision"] for r in self.r.history(limit=2)],[4,3])
        self.assertEqual([r["revision"] for r in self.r.history(before=3)],[2,1])
    def test_invalid_change(self):
        for kw in (dict(family="BTC"),dict(mode="paused"),dict(risk_percent=0),
                   dict(risk_percent=True),dict(risk_percent=101),dict(expected_revision=True)):
            with self.assertRaises(Invalid): self.change(**kw)
        self.assertEqual(self.r.history(),[])
    def test_scope_isolation(self):
        for kw in (dict(environment="live"),dict(symbol="BTCUSD")):
            with self.assertRaises(Invalid): Registry(self.path,**(self.scope|kw))
        with self.assertRaises(Invalid): Registry(self.path,**(self.scope|dict(account="other"))).snapshot()
    def test_existing_foreign_db_unchanged(self):
        p=Path(self.tmp.name)/"old.sqlite"
        with closing(sqlite3.connect(p)) as db, db: db.execute("CREATE TABLE other(x)")
        before=p.read_bytes()
        foreign=Registry(p,**self.scope)
        with self.assertRaises(Invalid): foreign.snapshot()
        with self.assertRaises(FileExistsError): foreign.initialize(initial_modes=self.modes)
        self.assertEqual(p.read_bytes(),before)
    def test_missing_db_not_created(self):
        p=Path(self.tmp.name)/"missing.sqlite"
        with self.assertRaises(sqlite3.OperationalError): ControlAPI(Registry(p,**self.scope),self.auth)
        self.assertFalse(p.exists())
    def test_explicit_initial_modes(self):
        p=Path(self.tmp.name)/"new.sqlite"
        with self.assertRaises(Invalid): Registry(p,**self.scope).initialize(initial_modes={})
        self.assertFalse(p.exists())
    def test_auth_required_every_endpoint(self):
        for path,method in ((PREFIX,"GET"),(PREFIX+"/history","GET"),(PREFIX+"/policy","POST")):
            for h in ({},{"X-Test-Owner":"yes"},{"Cookie":"pin=test"}):
                with self.assertRaises(PermissionError): self.call(method,path,h,self.payload())
        self.assertEqual(self.r.history(),[])
    def test_pin_adapter_required(self):
        self.auth.session_authorized=None
        with self.assertRaises(Invalid): ControlAPI(self.r,self.auth)
    def test_csrf_origin_required(self):
        for h in (self.headers|{"Origin":"https://evil.invalid"},self.headers|{"X-Nexus-Storage-CSRF":"wrong"}):
            with self.assertRaises(PermissionError): self.call("POST",PREFIX+"/policy",h,self.payload())
        self.assertEqual(self.r.history(),[])
    def test_api_confirmed_conflict(self):
        code,p=self.call("POST",PREFIX+"/policy",payload=self.payload())
        self.assertEqual(code,200)
        self.assertTrue(p["confirmed"])
        self.assertFalse(p["runtime_connected"])
        self.assertEqual(p["execution_effect"],"none")
        code,p=self.call("POST",PREFIX+"/policy",payload=self.payload(mode="disabled"))
        self.assertEqual(code,409)
        self.assertEqual(p["policy"]["revision"],1)
        self.assertEqual(self.r.history()[0]["actor"],self.auth.maintenance.owner_email)
    def test_invalid_payload(self):
        with self.assertRaises(Invalid): self.call("POST",PREFIX+"/policy",payload=self.payload(actor="spoof"))
    def test_no_runtime_actions(self):
        self.assertEqual(self.call("POST",PREFIX+"/resume",payload={})[0],404)
    def test_actual_http_mount(self):
        srv=HTTPServer(("127.0.0.1",0),mount(Base,self.api))
        thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
        def req(path,method="GET",h=None,body=None):
            conn=HTTPConnection("127.0.0.1",srv.server_port,timeout=3)
            try:
                conn.request(method,path,body=body,headers=self.headers if h is None else h)
                r=conn.getresponse()
                return r.status,r.read(),r.getheader("Content-Type")
            finally: conn.close()
        try:
            for path in (PAGE,PAGE+".js",PAGE+".css",PREFIX,PREFIX+"/history"):
                self.assertEqual(req(path,h={})[0],403)
                self.assertEqual(req(path)[0],200)
            self.assertIn(b"V2.3",req(PAGE)[1])
            self.assertEqual(req("/existing")[1],b"existing route")
            self.assertEqual(req(PREFIX,h=self.headers|{"Host":"evil.invalid"})[0],403)
            h=self.headers|{"Content-Type":"application/json"}
            self.assertEqual(req(PREFIX+"/policy","POST",h,'{"family":"a","family":"b"}')[0],400)
            self.assertEqual(req(PREFIX+"/policy","POST",h,json.dumps(self.payload()))[0],200)
            self.assertEqual(req(PREFIX+"/policy","POST",h,json.dumps(self.payload()))[0],409)
            self.assertEqual(len(self.r.history()),1)
        finally:
            srv.shutdown();srv.server_close();thread.join(timeout=3)

    def test_research_policy_consumers(self):
        from research.gold_v23 import arbitration as a, trend_pullback as tp, risk_allocation as ra, loss_recovery as lr
        from research.gold_v23.market_features import Features, Economics
        f=Features(600,605,100,99,2,99.9,100,prior_atr=2,ema9=99,ema21=98,
                   hourly_ema20=105,hourly_ema50=95,mid_direction=1,adx5=30,adx15=30,
                   macd=.5,prior_macd=.2)
        e=Economics(.01,.001,10,10000,.2,.1,0)
        t=tp.PullbackSetup(1,100,2,105,95,1,30,99,98,99,99,98,100,96,110,"fresh")
        cs=[a.Candidate(tp.FAMILY,600,t)]
        cap=ra.DemoCapital("delta_india_demo","XAUTUSD",1000,1000,20,True,False)
        _,modes,weights=self.r.research_inputs()
        self.assertIsNone(a.arbitrate(f,e,cs,modes=modes).selected)
        self.change(mode="enabled",risk_percent=50)
        _,modes,weights=self.r.research_inputs()
        p=ra.RiskPolicy(.01,.2,strategy_weights=weights)
        x=ra.allocate(f,e,cs,cap,p,modes=modes)
        self.assertEqual(x.status,"allocated")
        self.assertEqual(x.allocation.family_weight,.5)
        self.assertEqual(lr.recover(f,e,cs,cap,p,lr.Memory(),modes=modes).allocation,x.allocation)
        self.change(mode="disabled",expected_revision=1)
        _,modes,weights=self.r.research_inputs()
        self.assertIsNone(a.arbitrate(f,e,cs,modes=modes).selected)
