"""Offline runtime lifecycle and default-disabled integration."""
import unittest,sys,threading
from contextlib import contextmanager,closing
from types import ModuleType
from dataclasses import replace
from unittest.mock import patch
from research.gold_v23 import operational_runtime as rt,legacy_demo_transport as transport
from research.gold_v23.live_market import LiveMarket
from research.gold_v23 import shadow_trading as sh
import test_live_market as market
from test_integration import Adapter

class Gate:
    allowed=True
    @contextmanager
    def entry_window(self):yield self.allowed

class RuntimeTests(unittest.TestCase):
    setUp=market.MarketTests.setUp
    archive=market.MarketTests.archive
    collector_flat=market.MarketTests.collector_flat
    def make(self,enabled=False):
        return rt.Runtime(self.j,self.collector,self.feed,self.registry,self.config,
            transport=transport.LegacyDemoTransport(self.b,self.scope) if enabled else None,
            gate=Gate() if enabled else None,enabled=enabled,clock=lambda:self.b.now,adapter=Adapter(self.c))
    def gate_patch(self):
        mod=ModuleType("recover_trading.gold_runtime_gate");mod.EntryGate=Gate
        return patch.dict(sys.modules,{"recover_trading.gold_runtime_gate":mod})
    def test_default_disabled_does_not_prepare_or_submit(self):
        out=self.make().cycle()
        self.assertEqual(out["status"],"entry_preview",out)
        self.assertFalse(self.j.report()["commands"])
        self.assertFalse(any(c[0]!="GET" for c in self.calls))
        self.assertEqual(len(out["evaluated_families"]),6)
    def test_execution_requires_existing_gate_and_lease(self):
        with self.assertRaises(ValueError):self.make(True)
        with self.gate_patch():
            x=self.make(True)
            with self.assertRaises(RuntimeError):x.cycle()
    def test_last_valid_policy_persists_across_restart(self):
        x=self.make();self.assertEqual(x.cycle()["policy_revision"],0)
        with patch.object(self.registry,"research_inputs",side_effect=OSError("offline")):
            out=self.make().cycle()
        self.assertEqual(out["status"],"entry_preview",out)
        self.assertEqual(out["policy_revision"],0)
        self.assertTrue(any(w["code"]=="strategy_policy_warning_using_last_valid" for w in out["warnings"]))
    def test_retryable_market_failure_does_not_disable_runtime(self):
        self.rows=[];x=self.make()
        self.assertEqual(x.cycle()["status"],"market_read_retry")
        self.rows=[dict(time=t,open=100,high=101,low=99,close=100,volume=5)
            for t in range(216000-64*300,216000,300)]
        self.assertEqual(x.cycle()["status"],"entry_preview")
    def test_historical_gap_continues_native_decision_cycle(self):
        self.rows=self.rows[1:]
        out=self.make().cycle()
        self.assertEqual(out["status"],"entry_preview",out)
        self.assertIn("live_candle_history_gap",{w["code"] for w in out["warnings"]})
        self.assertFalse(self.j.report()["commands"])
    def test_paused_entry_prevents_reservation(self):
        with self.gate_patch():
            x=self.make(True);x._leased=True;x.gate.allowed=False
            self.assertEqual(x.cycle()["status"],"protected_entry_paused")
        self.assertFalse(self.j.report()["commands"])
    def test_reserved_entry_unknown_transport_is_never_retried(self):
        old=self.b._request;mutations=[]
        def send(method,path,**kw):
            if method=="GET":return old(method,path,**kw)
            mutations.append(kw);raise TimeoutError("uncertain fixture outcome")
        self.b._request=send
        with self.gate_patch():
            x=self.make(True);x._leased=True
            out=x.cycle();self.assertEqual(out["status"],"unknown",out)
            cid=self.j.report()["owner"]["entry_id"]
            self.b.receipts[cid]=dict(id=333,client_order_id=cid,product_id=777,side="buy",reduce_only=False,
                state="open",size=1,unfilled_size=1)
            self.assertEqual(x.cycle()["status"],"broker_read_retry")
        self.assertEqual(len(mutations),1)
    def test_fresh_reserved_no_attempt_can_resume_once(self):
        # Interrupt immediately after the existing Journal.entry reservation.
        with self.gate_patch():
            x=self.make(True);x._leased=True
            with patch.object(x,"_dispatch",return_value={"status":"interrupted_before_attempt"}):
                self.assertEqual(x.cycle()["status"],"interrupted_before_attempt")
            self.assertTrue(self.j.report()["pending"])
            old=self.b._request;mutations=[]
            def send(method,path,**kw):
                if method=="GET":return old(method,path,**kw)
                mutations.append(kw);return {"id":333}
            self.b._request=send
            self.assertEqual(x.cycle()["status"],"acknowledged")
        self.assertEqual(len(mutations),1)
    def test_stale_unattempted_reservation_expires_without_send(self):
        with self.gate_patch():
            x=self.make(True);x._leased=True
            with patch.object(x,"_dispatch",return_value={"status":"interrupted"}):x.cycle()
            self.b.now+=31
            self.assertEqual(x.cycle()["status"],"expired_unattempted_reservation")
        self.assertFalse(self.j.report()["pending"])
        self.assertIsNone(self.j.report()["owner"])
    def test_reporting_failure_does_not_terminate_controller_loop(self):
        with self.gate_patch():
            x=self.make(True)
            mod=ModuleType("recover_trading.gold_v2_runtime");mod.LOCK_ROOT=self.root
            @contextmanager
            def owner_lock(root,account):yield
            mod.owner_lock=owner_lock
            stop=threading.Event();count=[]
            def observe(event):
                count.append(event);stop.set();raise OSError("dashboard offline")
            with patch.dict(sys.modules,{"recover_trading.gold_v2_runtime":mod}):
                with patch.object(x,"cycle",return_value={"status":"no_candidate"}):x.run(stop,observe=observe)
            self.assertEqual(len(count),1);self.assertFalse(x._leased)

    def test_abrupt_exit_after_attempt_fence_does_not_resend(self):
        import subprocess,os
        from pathlib import Path
        with self.gate_patch():
            x=self.make(True);x._leased=True
            with patch.object(x,"_dispatch",return_value={"status":"interrupted"}):x.cycle()
        cid=self.j.report()["owner"]["entry_id"];snap=self.collector_flat()
        code="""import os,sys
from research.gold_v23.demo_execution import Journal
from research.gold_v23.execution_contract import Scope
from research.gold_v23.shadow_trading import loads
j=Journal(sys.argv[1],Scope('12345',777))
s=loads(sys.argv[3]);m=loads(sys.argv[4])
j.dispatch(sys.argv[2],lambda req:os._exit(71),enabled=True,snapshot=s,now=s.at,modes=m)
"""
        env=dict(os.environ,PYTHONDONTWRITEBYTECODE="1")
        code=code.replace("s=loads(sys.argv[3]);m=loads(sys.argv[4])", "from research.gold_v23.execution_contract import Snapshot\nd=loads(sys.argv[3]);d['scope']=Scope(**d['scope']);s=Snapshot(**d);m=loads(sys.argv[4])")
        from dataclasses import asdict
        p=subprocess.run([sys.executable,"-B","-c",code,str(self.j.path),cid,sh.dumps(asdict(snap)),sh.dumps({k:'enabled' for k in self.registry.snapshot()['settings']})],env=env,capture_output=True)
        self.assertEqual(p.returncode,71,p.stderr.decode())
        with closing(self.j.connect(True)) as db:
            self.assertEqual(self.j.pending(db)[2],"attempting")
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")
        sent=[]
        out=self.j.dispatch(cid,lambda req:sent.append(req),enabled=True,snapshot=snap,now=snap.at,modes={k:'enabled' for k in self.registry.snapshot()['settings']})
        self.assertEqual(out['status'],'already_recorded_or_missing');self.assertFalse(sent)

    def test_abrupt_uncommitted_state_change_rolls_back(self):
        import subprocess,os
        before=self.j.report()
        code="""import os,sys
from research.gold_v23.demo_execution import Journal
from research.gold_v23.execution_contract import Scope
j=Journal(sys.argv[1],Scope('12345',777))
db=j.connect();db.execute('BEGIN IMMEDIATE');s=j.state(db);s['last_boundary']=999999;j.save(db,s);os._exit(72)
"""
        p=subprocess.run([sys.executable,'-B','-c',code,str(self.j.path)],env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'),capture_output=True)
        self.assertEqual(p.returncode,72,p.stderr.decode())
        self.assertEqual(self.j.report(),before)
        with closing(self.j.connect(True)) as db:self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0],'ok')

    def test_broker_transport_error_retries_without_mode_change(self):
        x=self.make()
        with patch.object(self.feed,'leverage',side_effect=RuntimeError('private upstream text')):
            out=x.cycle()
        self.assertEqual(out['status'],'observation_retry')
        self.assertNotIn('private upstream text',str(out))
        self.assertEqual(x.cycle()['status'],'entry_preview')

    def test_learning_reporting_failure_cannot_stop_observation(self):
        with patch('research.gold_v23.operational_learning.sync',side_effect=OSError('fixture ledger unavailable')):
            out=self.make().cycle()
        self.assertEqual(out['status'],'entry_preview')
        self.assertTrue(any(w['code']=='learning_projection_unavailable' for w in out['warnings']))

    def test_existing_calendar_prevents_future_entry_without_new_global_pause(self):
        with self.gate_patch():
            x=self.make(True);x._leased=True;x.entry_calendar=lambda now:'existing_calendar'
            out=x.cycle()
        self.assertEqual(out['status'],'entry_scanning_paused');self.assertTrue(x.enabled)
        self.assertFalse(self.j.report()['commands'])

    def test_existing_real_account_flock_excludes_second_controller(self):
        import ast,fcntl
        from pathlib import Path
        from contextlib import contextmanager
        import hashlib,json
        root=Path(__file__).resolve().parents[3]
        rel="recover_trading/gold_v2_runtime.py"
        manifest=root/"gold-v23-runtime-manifest.json"
        if manifest.is_file():
            source=root/rel
            expected=json.loads(manifest.read_bytes())["sha256"][rel]
            self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(),expected)
        else:
            source=root/"releases/gold-v22/source"/rel
        tree=ast.parse(source.read_text())
        defs=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ('account_id','owner_lock')]
        ns=dict(Path=Path,contextmanager=contextmanager,fcntl=fcntl)
        exec(compile(ast.Module(body=defs,type_ignores=[]),str(source),'exec'),ns)
        module=ModuleType('recover_trading.gold_v2_runtime');module.owner_lock=ns['owner_lock'];module.LOCK_ROOT=self.root
        stop=threading.Event();stop.set()
        with self.gate_patch():
            x=self.make(True)
            with patch.dict(sys.modules,{'recover_trading.gold_v2_runtime':module}):
                with ns['owner_lock'](self.root,self.scope.account_id):
                    inode=(self.root/('gold-'+self.scope.account_id+'.lock')).stat().st_ino
                    with self.assertRaises(BlockingIOError):x.run(stop)
                x.run(stop)
                self.assertEqual((self.root/('gold-'+self.scope.account_id+'.lock')).stat().st_ino,inode)
        self.assertFalse(x._leased);self.assertFalse(self.j.report()['commands'])

    def test_recovered_unattempted_entry_respects_the_existing_calendar(self):
        with self.gate_patch():
            x=self.make(True);x._leased=True
            with patch.object(x,'_dispatch',return_value={'status':'interrupted'}):x.cycle()
            x.entry_calendar=lambda now:'existing_calendar'
            self.assertEqual(x.cycle()['status'],'entry_scanning_paused')
        with closing(self.j.connect(True)) as db:self.assertEqual(self.j.pending(db)[2],'reserved')

    def test_accounting_backlog_does_not_gate_flat_preview(self):
        from research.gold_v23 import accounting_worker as aw
        with closing(self.j.connect()) as db,db:
            db.execute("INSERT INTO closed VALUES(?,?)",("old-trade",sh.dumps(dict(entry_id="old-trade",accounting_backlog=dict(status="pending",attempts=0,next_retry_at=0)))))
        w=aw.RecoveryWorker(self.j,lambda: (_ for _ in ()).throw(RuntimeError("fixture")),clock=lambda:self.b.now)
        self.assertEqual(w.step(),"accounting_retry_warning")
        self.assertEqual(self.make().cycle()["status"],"entry_preview")
        self.assertIsNone(self.j.report()["owner"])

    def test_worker_network_wait_does_not_block_scan(self):
        from research.gold_v23 import accounting_worker as aw
        with closing(self.j.connect()) as db,db:
            db.execute("INSERT INTO closed VALUES(?,?)",("old-trade",sh.dumps(dict(entry_id="old-trade",accounting_backlog=dict(status="pending",attempts=0,next_retry_at=0)))))
        entered=threading.Event();release=threading.Event()
        def factory():
            entered.set();release.wait(5);raise RuntimeError("fixture")
        w=aw.RecoveryWorker(self.j,factory,clock=lambda:self.b.now)
        t=threading.Thread(target=w.step);t.start()
        try:
            self.assertTrue(entered.wait(2))
            self.assertEqual(self.make().cycle()["status"],"entry_preview")
            self.assertTrue(t.is_alive())
        finally:
            release.set();t.join(3)
        self.assertFalse(t.is_alive())

    def test_worker_lifecycle_under_runtime_lease(self):
        from research.gold_v23 import accounting_worker as aw
        with self.gate_patch():
            x=self.make(True)
            x.recovery_worker=aw.RecoveryWorker(self.j,lambda:None,clock=lambda:self.b.now)
            mod=ModuleType("recover_trading.gold_v2_runtime");mod.LOCK_ROOT=self.root
            @contextmanager
            def owner_lock(root,account):yield
            mod.owner_lock=owner_lock
            stop=threading.Event();started=threading.Event()
            def step():
                started.set();return "accounting_idle"
            def cycle():
                self.assertTrue(started.wait(2));stop.set();return {"status":"fixture"}
            with patch.dict(sys.modules,{"recover_trading.gold_v2_runtime":mod}),patch.object(x.recovery_worker,"step",side_effect=step),patch.object(x,"cycle",side_effect=cycle):
                x.run(stop)
            self.assertFalse(x._leased)
            self.assertFalse(any(t.name=="gold-accounting-recovery" and t.is_alive() for t in threading.enumerate()))

    def test_closure_immediate_rescan_uses_fresh_cycle(self):
        from unittest.mock import Mock
        with self.gate_patch():
            x=self.make(True)
            mod=ModuleType("recover_trading.gold_v2_runtime");mod.LOCK_ROOT=self.root
            @contextmanager
            def owner_lock(root,account):yield
            mod.owner_lock=owner_lock
            stop=Mock(wraps=threading.Event())
            events=[]
            def cycle():
                if not events:
                    return dict(status="flat_attribution_unverified",lifecycle="flat_attribution_unverified",rescan_immediately=True)
                stop.set()
                return dict(status="fixture")
            with patch.dict(sys.modules,{"recover_trading.gold_v2_runtime":mod}),patch.object(x,"cycle",side_effect=cycle):
                x.run(stop,observe=events.append)
            self.assertEqual(len(events),2)
            self.assertEqual(stop.wait.call_count,1)
            self.assertFalse(x._leased)

    def test_rapid_reentry_defers_learning_until_fresh_cycle(self):
        x=self.make()
        closure=dict(status="flat_attribution_unverified",lifecycle="flat_attribution_unverified",rescan_immediately=True)
        with patch.object(x,"_cycle",side_effect=[closure,dict(status="entry_preview")]),patch("research.gold_v23.operational_learning.sync",return_value=dict(recorded=0,warnings=[])) as sync:
            out=x.cycle()
            self.assertTrue(out["learning_projection_deferred"])
            sync.assert_not_called()
            self.assertEqual(x.cycle()["status"],"entry_preview")
            sync.assert_called_once()

    def test_rapid_reentry_bounded_followup(self):
        from unittest.mock import Mock
        with self.gate_patch():
            x=self.make(True)
            mod=ModuleType("recover_trading.gold_v2_runtime");mod.LOCK_ROOT=self.root
            @contextmanager
            def owner_lock(root,account):yield
            mod.owner_lock=owner_lock
            stop=Mock(wraps=threading.Event())
            stop.wait.side_effect=lambda timeout:stop.set()
            closure=dict(status="closed",lifecycle="closed",rescan_immediately=True)
            with patch.dict(sys.modules,{"recover_trading.gold_v2_runtime":mod}),patch.object(x,"cycle",return_value=closure) as cycle:
                x.run(stop)
            self.assertEqual(cycle.call_count,2)
            stop.wait.assert_called_once()

    def test_stale_reservation_expiry_does_not_require_broker(self):
        with self.gate_patch():
            x=self.make(True);x._leased=True
            with patch.object(x,"_dispatch",return_value={"status":"interrupted"}):x.cycle()
            self.b.now+=31
            with patch.object(x.collector,"collect",side_effect=AssertionError("broker forbidden")) as collect:
                out=x.cycle()
                self.assertEqual(out["status"],"expired_unattempted_reservation")
                self.assertTrue(out["rescan_immediately"])
                collect.assert_not_called()
        self.assertFalse(self.j.report()["pending"])

    def test_recovered_entry_rechecks_current_flatness(self):
        from types import SimpleNamespace
        with self.gate_patch():
            x=self.make(True);x._leased=True
            with patch.object(x,"_dispatch",return_value={"status":"interrupted"}):x.cycle()
            with patch("research.gold_v23.operational_runtime.verify_current_flatness",return_value=SimpleNamespace(flat=lambda:False)),patch.object(x.transport,"dispatch") as send:
                self.assertEqual(x.cycle()["status"],"current_exposure_not_flat")
                send.assert_not_called()
        self.assertTrue(self.j.report()["pending"])

    def test_independent_strategy_failure_does_not_abort_other_families(self):
        from research.gold_v23.arbitration import FAMILIES
        x=self.make()
        healthy=self.c.module.FAMILY
        broken=next(f for f in FAMILIES if f!=healthy)
        original=x.adapter.signals;seen=[]
        def signals(family,bars,config):
            seen.append(family)
            if family==broken:raise RuntimeError("fixture")
            return original(family,bars,config)
        with patch.object(x.adapter,"available",return_value=True),patch.object(x.adapter,"signals",side_effect=signals):
            out=x.cycle()
        self.assertEqual(out["status"],"entry_preview",out)
        self.assertEqual(set(seen),set(FAMILIES))
        self.assertGreater(out["candidates"],0)
        self.assertEqual(next(r for r in out["family_evaluations"] if r["family"]==broken)["status"],"evaluation_failed")

    def test_fresh_all_family_evaluation_after_actual_journal_closure(self):
        from test_operational_binding import BindingTests
        from research.gold_v23.arbitration import FAMILIES
        from research.gold_v23 import operational_preview as op
        self.fill=BindingTests.fill.__get__(self)
        self.leg=BindingTests.leg.__get__(self)
        cid,p,q=BindingTests.prepare(self)
        seed,_=op.owned_seed(self.j)
        obs=self.collector.collect(seed=seed,leverage=20)
        self.assertEqual(self.j.observe(obs.snapshot,obs.entry,now=self.b.now)["status"],"owned_open")
        self.b.rows=[];self.b.orders=[];self.b.now+=2
        x=self.make()
        self.assertEqual(x.cycle()["status"],"flat_attribution_unverified")
        self.assertIsNone(self.j.report()["owner"])
        self.assertEqual(len(self.j.accounting_pending(now=self.b.now)),1)
        seen=[]
        original=x.adapter.signals
        def signals(family,bars,config):
            seen.append(family);return original(family,bars,config)
        self.b.calls.clear()
        with patch.object(x.adapter,"available",return_value=True),patch.object(x.adapter,"signals",side_effect=signals),patch.object(self.b,"fills_page",side_effect=AssertionError("history forbidden")):
            out=x.cycle()
        self.assertEqual(out["status"],"entry_preview",out)
        self.assertEqual(seen,list(FAMILIES))
        self.assertIn("ticker",self.b.calls)
        self.assertEqual(len(out["family_evaluations"]),6)
        self.assertEqual(len(self.j.accounting_pending(now=self.b.now)),1)

    def test_lifecycle_analytics_failure_is_warning_only(self):
        x=self.make()
        with patch.object(x.lifecycle_metrics,"observe",side_effect=RuntimeError("fixture")):
            out=x.cycle()
        self.assertEqual(out["status"],"entry_preview")
        self.assertIn("lifecycle_analytics_unavailable",{w["code"] for w in out["warnings"]})
