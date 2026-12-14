import unittest, tempfile, threading, os
from pathlib import Path
from dataclasses import replace
from http.server import HTTPServer
from http.client import HTTPConnection
from unittest.mock import patch
from research.gold_v23 import system_monitor as sm
from research.gold_v23.system_api import SystemAPI, mount, PREFIX, PAGE
from test_strategy_control import ExistingAPI, Base

class SystemTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.proc=self.root/"proc";self.proc.mkdir()
        self.db=self.root/"learning.sqlite"
        self.db.write_bytes(b"x"*1024)
        (self.proc/"meminfo").write_text("MemTotal: 1000 kB\nMemAvailable: 500 kB\n")
        self.cpu("100 0 100 800 0 0 0 0")
        self.tick=1.
        self.scope=dict(account_id="demo-research",environment="delta_india_demo",symbol="XAUTUSD")
        self.h=sm.Health(**self.scope,observed_at=1000,service_running=True,service_restarts=0,
                         market_observed_at=990,scanner_observed_at=995,controller_status="holding")
        self.monitor=self.make()
    def cpu(self,values):
        (self.proc/"stat").write_text("cpu "+values+" 0 0\n")
    def make(self,**kw):
        return sm.Monitor(**(self.scope|dict(disk_path=self.root,databases=(sm.Database("learning",self.db),),
                    health_provider=lambda:self.h,proc_root=self.proc,monotonic=lambda:self.tick)|kw))
    def codes(self,r): return {w["code"] for w in r["warnings"]}
    def report(self,now=1000): return self.monitor.report(as_of=now)
    def test_initial_readonly(self):
        before=self.db.read_bytes()
        r=self.report()
        self.assertEqual(r["memory"]["used_percent"],50)
        self.assertEqual(r["storage"]["logical_bytes"],1024)
        self.assertEqual(r["storage"]["observed_files"],1)
        self.assertEqual(r["health"]["market_age_seconds"],10)
        self.assertEqual(r["health"]["scanner_age_seconds"],5)
        self.assertIsNone(r["cpu"])
        self.assertIn("cpu_baseline_pending",self.codes(r))
        self.assertIn("database_growth_baseline_pending",self.codes(r))
        self.assertEqual(self.db.read_bytes(),before)
        self.assertEqual(r["execution_effect"],"none")
        for k in ("automatic_cleanup","automatic_restart","trading_shutdown","runtime_connected"):
            self.assertFalse(r[k])
    def test_cpu_delta_and_high_warning(self):
        self.report();self.tick+=2;self.cpu("190 0 105 805 0 0 0 0")
        r=self.report(now=1002)
        self.assertAlmostEqual(r["cpu"]["used_percent"],95)
        self.assertIn("cpu_usage_high",self.codes(r))
    def test_cpu_rapid_refresh_preserves_baseline(self):
        self.report();self.tick+=.1;self.cpu("101 0 100 801 0 0 0 0")
        self.assertIsNone(self.report()["cpu"])
        self.tick+=1;self.cpu("110 0 100 810 0 0 0 0")
        self.assertAlmostEqual(self.report(now=1001)["cpu"]["used_percent"],50)
    def test_cpu_reset(self):
        self.report();self.tick+=2;self.cpu("1 0 1 8 0 0 0 0")
        self.assertIn("cpu_interval_unavailable",self.codes(self.report(now=1002)))
    def test_memory_missing_and_high(self):
        (self.proc/"meminfo").write_text("MemTotal: 1000 kB\nMemAvailable: 100 kB\n")
        self.assertIn("memory_usage_high",self.codes(self.report()))
        (self.proc/"meminfo").unlink()
        self.assertIsNone(self.report()["memory"])
    def test_disk_threshold(self):
        fake=type("VFS",(),dict(f_blocks=1000,f_frsize=1024,f_bavail=50,f_bfree=100))()
        with patch.object(sm.os,"statvfs",return_value=fake):
            r=self.report()
        self.assertEqual(r["disk"]["used_percent"],90)
        self.assertEqual(r["disk"]["reserved_bytes"],50*1024)
        self.assertTrue({"disk_usage_high","disk_free_low"}<=self.codes(r))
    def test_sidecars_and_allocated(self):
        for suffix,n in (("-wal",4096),("-shm",2048),("-journal",512)):
            Path(str(self.db)+suffix).write_bytes(b"a"*n)
        r=self.report()["databases"][0]
        self.assertEqual(r["sidecar_bytes"],6656)
        self.assertEqual(r["logical_bytes"],7680)
        self.assertGreaterEqual(r["allocated_bytes"],0)
    def test_growth_and_shrink(self):
        self.monitor=self.make(thresholds=replace(sm.Thresholds(),database_growth_bytes_per_hour=1000))
        self.report()
        self.db.write_bytes(b"x"*2048)
        r=self.report(now=1060)
        self.assertAlmostEqual(r["databases"][0]["growth_bytes_per_hour"],61440)
        self.assertIn("database_growth_high",self.codes(r))
        self.db.write_bytes(b"x"*512)
        self.assertLess(self.report(now=1120)["databases"][0]["growth_bytes_per_hour"],0)
    def test_growth_bounded_and_rapid_poll(self):
        self.report()
        for i in range(1,60): self.report(now=1000+i)
        self.assertEqual(self.report(now=1060)["databases"][0]["growth_interval_seconds"],60)
        for i in range(2,125): self.report(now=1000+60*i)
        self.assertEqual(len(self.monitor.samples["learning"]),sm.MAX_SAMPLES)
    def test_growth_reset(self):
        self.report();self.report(now=1060)
        r=self.report(now=1001)
        self.assertIn("database_clock_reset",self.codes(r))
        self.assertIsNone(r["databases"][0]["growth_bytes_per_hour"])
    def test_missing_db_no_creation(self):
        self.db.unlink()
        r=self.report()
        self.assertIsNone(r["storage"]["logical_bytes"])
        self.assertIn("database_unavailable",self.codes(r))
        self.assertFalse(self.db.exists())
    def test_symlink_rejected(self):
        self.db.unlink();other=self.root/"other";other.write_bytes(b"test");self.db.symlink_to(other)
        self.assertIn("database_unavailable",self.codes(self.report()))
        self.assertEqual(other.read_bytes(),b"test")
    def test_health_stale_unknown(self):
        self.h=replace(self.h,service_running=False,service_restarts=2,controller_status="unknown")
        r=self.report(now=1100)
        self.assertTrue({"service_health_stale","service_not_running_or_unknown","service_restarts_reported",
                         "market_data_stale","scanner_stale","controller_status_unknown"}<=self.codes(r))
        self.assertEqual(r["health"]["execution_readiness"],"unconfirmed")
    def test_future_health_and_missing(self):
        self.h=replace(self.h,market_observed_at=1001,scanner_observed_at=None)
        r=self.report()
        self.assertIsNone(r["health"]["market_age_seconds"])
        self.assertIn("market_data_timestamp_unavailable",self.codes(r))
        self.h=replace(self.h,observed_at=1001)
        self.assertIsNone(self.report()["health"])
        self.monitor=self.make(health_provider=None)
        self.assertIn("service_health_unavailable",self.codes(self.report()))
    def test_provider_failure_isolated(self):
        def fail(): raise RuntimeError("provider down")
        self.monitor=self.make(health_provider=fail)
        r=self.report()
        self.assertIsNotNone(r["disk"])
        self.assertIn("service_health_unavailable",self.codes(r))
    def test_scope_and_config(self):
        self.h=replace(self.h,account_id="other")
        self.assertIsNone(self.report()["health"])
        for kw in (dict(environment="live"),dict(symbol="BTCUSD"),dict(thresholds=replace(sm.Thresholds(),cpu_percent=101)),
                   dict(databases=(sm.Database("x",Path("relative")),)),dict(databases=(sm.Database("x",self.db),sm.Database("x",self.db)))):
            with self.assertRaises(ValueError): self.make(**kw)
    def test_unconfigured_inventory(self):
        self.monitor=self.make(databases=())
        r=self.report()
        self.assertIn("database_inventory_unconfigured",self.codes(r))
        self.assertFalse(r["storage"]["inventory_complete"])
    def test_api_and_http(self):
        auth=ExistingAPI()
        api=SystemAPI(self.monitor,auth,clock=lambda:1000)
        h={"X-Test-Owner":"yes","Cookie":"pin=test"}
        with self.assertRaises(PermissionError): api.dispatch("GET",PREFIX,{},"127.0.0.1")
        self.assertEqual(api.dispatch("POST",PREFIX,h,"127.0.0.1")[0],405)
        with self.assertRaises(ValueError): api.dispatch("GET",PREFIX+"?path=/",h,"127.0.0.1")
        srv=HTTPServer(("127.0.0.1",0),mount(Base,api))
        thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
        def req(path,method="GET",headers=None):
            c=HTTPConnection("127.0.0.1",srv.server_port,timeout=3)
            try:
                c.request(method,path,headers=h if headers is None else headers)
                r=c.getresponse();return r.status,r.read()
            finally:c.close()
        try:
            for path in (PAGE,PAGE+".css",PAGE+".js",PREFIX):
                self.assertEqual(req(path,headers={})[0],403)
                self.assertEqual(req(path)[0],200)
            self.assertEqual(req(PREFIX,"POST")[0],405)
            self.assertEqual(req(PAGE,"HEAD")[1],b"")
            self.assertEqual(req("/existing")[1],b"existing route")
            self.assertEqual(req(PAGE,headers=h|{"Host":"evil.invalid"})[0],403)
        finally:
            srv.shutdown();srv.server_close();thread.join(timeout=3)

    def test_composed_dashboard(self):
        from research.gold_v23 import strategy_control as sc, control_api as ca
        from research.gold_v23 import strategy_memory as mem, strategy_analytics as sa, analytics_api as aa
        from research.gold_v23 import position_intelligence as pi, position_api as pa
        from research.gold_v23 import trade_review as tr, review_api as ra
        policy=sc.Registry(self.root/"settings.sqlite",account=self.scope["account_id"],
            environment="delta_india_demo",symbol="XAUTUSD")
        policy.initialize(initial_modes={k:"shadow" for k in sc.DEFAULTS})
        ledger=self.root/"actual-learning.sqlite"
        with mem.Ledger(ledger,**self.scope): pass
        auth=ExistingAPI()
        h=ca.mount(Base,ca.ControlAPI(policy,auth))
        h=aa.mount(h,aa.AnalyticsAPI(sa.Analytics(ledger,**self.scope),auth,clock=lambda:1000))
        h=pa.mount(h,pa.PositionAPI(pi.Monitor(lambda:None,**self.scope),auth,clock=lambda:1000))
        h=ra.mount(h,ra.ReviewAPI(tr.Reviews(ledger,**self.scope),auth,clock=lambda:1000))
        h=mount(h,SystemAPI(self.monitor,auth,clock=lambda:1000))
        srv=HTTPServer(("127.0.0.1",0),h)
        thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
        headers={"X-Test-Owner":"yes","Cookie":"pin=test"}
        try:
            before=ledger.read_bytes()
            for route in (ca.PAGE,aa.PAGE,pa.PAGE,ra.PAGE,PAGE,PREFIX,
                          aa.PREFIX+"?start=0&end=1000",ra.PREFIX+"?start=0&end=1000"):
                c=HTTPConnection("127.0.0.1",srv.server_port,timeout=3)
                try:
                    c.request("GET",route,headers=headers)
                    r=c.getresponse();self.assertEqual(r.status,200);r.read()
                finally: c.close()
            self.assertEqual(policy.snapshot()["revision"],0)
            self.assertEqual(ledger.read_bytes(),before)
        finally:
            srv.shutdown();srv.server_close();thread.join(timeout=3)
    def test_missing_disk_does_not_hide_other_components(self):
        self.monitor=self.make(disk_path=self.root/"missing")
        r=self.report()
        self.assertIsNone(r["disk"])
        self.assertIsNotNone(r["memory"])
        self.assertIn("disk_unavailable",self.codes(r))
