"""Real HTTP, signed Access assertions and disposable policy files only."""
import importlib.util
import json
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sqlite3
import tempfile
from threading import Thread
import time
import unittest

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from research.gold_v22.dashboard.backend import AccessBoundary, StrategyAPI, Analytics, EPOCH, mount
from research.gold_v22.strategy_registry import Registry

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("existing_storage",ROOT/"releases/gold-v22-dashboard/source/src/tradebot/dashboard_storage.py")
storage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(storage)
A = "mark_trend_pullback"
N = "mark_vwap_mean_reversion"


class ExistingHandler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def _headers(self,size,mime,code=200):
        self.send_response(code)
        for k,v in {"Content-Type":mime,"Content-Length":str(size),"Cache-Control":"no-store"}.items():
            self.send_header(k,v)
        self.end_headers()
    def do_GET(self):
        self._headers(2,"application/json");self.wfile.write(b"{}")
    def do_POST(self): self._headers(0,"application/json",405)


class DashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537,key_size=2048)
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(cls.key.public_key()))
        jwk.update(kid="fixture",alg="RS256",use="sig")
        cls.keys = jwt.PyJWKSet.from_dict({"keys":[jwk]})

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)/"policy.sqlite"
        self.registry = Registry(self.path);self.registry.initialize()
        self.auth = storage.StorageMaintenance(Path(self.tmp.name).resolve(),"owner@example.test")
        access = AccessBoundary("https://fixture.cloudflareaccess.com","dashboard",["owner-sub"],lambda:self.keys)
        self.api = StrategyAPI(self.registry,self.auth,access)
        self.server = ThreadingHTTPServer(("127.0.0.1",0),mount(ExistingHandler,self.api,["tradingbot.micirql.com"]))
        self.thread = Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.addCleanup(self.close_server)

    def close_server(self):
        self.server.shutdown();self.server.server_close();self.thread.join()

    def token(self,**changes):
        now = int(time.time())
        claims = dict(iss="https://fixture.cloudflareaccess.com",aud="dashboard",sub="owner-sub",iat=now,exp=now+120)
        claims.update(changes)
        return jwt.encode(claims,self.key,algorithm="RS256",headers={"kid":"fixture"})

    def call(self,method="GET",path="/api/gold/strategies",payload=None,headers=None):
        h={"Host":"tradingbot.micirql.com","Origin":"https://tradingbot.micirql.com",
           "Cf-Access-Jwt-Assertion":self.token(),"Cf-Access-Authenticated-User-Email":"owner@example.test",
           "X-Nexus-Storage-CSRF":self.auth.csrf,"Content-Type":"application/json"}
        h.update(headers or {})
        raw = json.dumps(payload) if payload is not None else None
        conn = HTTPConnection("127.0.0.1",self.server.server_port,timeout=8)
        try:
            conn.request(method,path,raw,h);r=conn.getresponse();body=r.read()
            return r.status,json.loads(body) if body else None,r.getheader("Cache-Control")
        finally: conn.close()

    def edit(self,family=A,mode="paused",revision=0,**kw):
        return self.call("POST","/api/gold/strategies/policy",
                         dict(family=family,mode=mode,expected_revision=revision),**kw)

    def test_confirmed_policy_and_durable_audit(self):
        code,result,_=self.edit()
        self.assertEqual(code,200);self.assertTrue(result["confirmed"])
        self.assertEqual(Registry(self.path).snapshot()["modes"][A],"paused")
        code,body,cache=self.call()
        self.assertEqual((code,cache),(200,"no-store"))
        self.assertEqual(body["policy"],result["policy"])
        code,body,_=self.call(path="/api/gold/strategies/history")
        self.assertEqual(body["audit"][0]["actor"],"owner@example.test")
        self.assertEqual(body["audit"][0]["revision"],1)

    def test_stale_revision_returns_current_policy(self):
        self.edit()
        code,body,_=self.edit(mode="shadow")
        self.assertEqual((code,body["error"]),(409,"stale_revision"))
        self.assertEqual(body["policy"]["revision"],1)

    def test_forged_email_header_without_signed_access_is_denied(self):
        self.assertEqual(self.edit(headers={"Cf-Access-Jwt-Assertion":""})[0],403)
        self.assertEqual(self.registry.snapshot()["revision"],0)

    def test_wrong_subject_audience_issuer_and_expiry(self):
        for claims in [dict(sub="viewer"),dict(aud="approval-app"),dict(iss="https://other.cloudflareaccess.com"),dict(exp=int(time.time())-1)]:
            with self.subTest(claims=claims):
                self.assertEqual(self.edit(headers={"Cf-Access-Jwt-Assertion":self.token(**claims)})[0],403)

    def test_origin_csrf_and_existing_owner_enforced(self):
        for h in [{"Origin":"https://evil.test"},{"X-Nexus-Storage-CSRF":"wrong"},
                  {"Cf-Access-Authenticated-User-Email":"viewer@example.test"},{"Host":"evil.test"}]:
            with self.subTest(headers=h): self.assertEqual(self.edit(headers=h)[0],403)

    def test_actor_and_unknown_fields_cannot_be_supplied(self):
        payload=dict(family=A,mode="paused",expected_revision=0,actor="forged")
        self.assertEqual(self.call("POST","/api/gold/strategies/policy",payload)[0],400)

    def test_existing_pin_session_is_required_with_valid_access_assertion(self):
        self.api.session_authorized = lambda headers: headers.get("Cookie")=="fixture-pin=valid"
        self.assertEqual(self.call()[0],403)
        self.assertEqual(self.edit()[0],403)
        self.assertEqual(self.registry.snapshot()["revision"],0)
        self.assertEqual(self.call(headers={"Cookie":"fixture-pin=valid"})[0],200)
        self.assertEqual(self.edit(headers={"Cookie":"fixture-pin=valid"})[0],200)

    def test_control_page_uses_same_owner_and_pin_authorization(self):
        self.close_server()
        page=Path(self.tmp.name)/"strategy-controls.html"
        page.write_text("<html>Strategy controls</html>")
        self.api.session_authorized = lambda headers: headers.get("Cookie")=="fixture-pin=valid"
        self.server=ThreadingHTTPServer(("127.0.0.1",0),mount(ExistingHandler,self.api,["tradingbot.micirql.com"],ui=page))
        self.thread=Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.assertEqual(self.call(path="/strategy-controls")[0],403)
        self.assertEqual(self.call(path="/strategy-controls",headers={"Cookie":"fixture-pin=valid","Cf-Access-Jwt-Assertion":""})[0],403)
        conn=HTTPConnection("127.0.0.1",self.server.server_port,timeout=8)
        conn.request("GET","/strategy-controls",headers={"Host":"tradingbot.micirql.com","Cookie":"fixture-pin=valid","Cf-Access-Jwt-Assertion":self.token()})
        response=conn.getresponse()
        self.assertEqual(response.status,200)
        self.assertIn(b"Strategy controls",response.read());conn.close()

    def test_new_strategy_confirmed_promotion_and_mode_updates(self):
        self.assertEqual(self.edit(N,"enabled")[0],200)
        self.assertEqual(self.edit(N,"paused",1)[0],200)
        self.assertEqual(self.edit(N,"shadow",2)[0],200)

    def test_analytics_failure_does_not_change_policy_or_other_routes(self):
        code,body,_=self.call(path=f"/api/gold/strategies/analytics?start={EPOCH}&end={EPOCH+86400}&mode=executed")
        self.assertEqual((code,body["severity"]),(503,"warning"))
        self.assertEqual(self.call(path="/api/system-health")[0],200)
        self.assertEqual(self.registry.snapshot()["revision"],0)
        self.assertEqual(self.edit()[0],200)
        self.assertEqual(self.call("POST","/api/fire",{})[0],405)

    def test_missing_policy_is_not_created_by_read_or_edit(self):
        missing=Path(self.tmp.name)/"missing.sqlite";self.api.registry=Registry(missing)
        self.assertEqual(self.call()[0],503);self.assertEqual(self.edit()[0],503)
        self.assertFalse(missing.exists())

    def test_no_opt_in_does_not_change_existing_handler(self):
        self.assertIs(mount(ExistingHandler,None),ExistingHandler)

    def test_restart_and_dashboard_absence_preserve_last_policy(self):
        self.edit(mode="shadow")
        # Engine consumes the local registry, independently of an HTTP session.
        self.assertEqual(Registry(self.path).snapshot()["modes"][A],"shadow")
        self.assertEqual(Registry(self.path).snapshot()["revision"],1)

    def test_analytics_epoch_scope_and_shadow_separation(self):
        p=Path(self.tmp.name)/"export.json";now=int(time.time())
        doc=dict(account="fixture",symbol="XAUTUSD",environment="demo",currency="USD",
                 reporting_epoch=EPOCH,observed_at=now,episodes=[],events=[])
        p.write_text(json.dumps(doc))
        a=Analytics(p,"fixture")
        value=a.read(EPOCH,EPOCH+86400,"shadow")
        self.assertEqual(value["mode"],"shadow");self.assertIsNone(value["verified_net_pnl"])
        with self.assertRaises(ValueError):a.read(EPOCH-1,EPOCH+86400,"executed")
        doc["account"]="other";p.write_text(json.dumps(doc))
        with self.assertRaises(ValueError):a.read(EPOCH,EPOCH+86400,"executed")


if __name__=="__main__":unittest.main()
