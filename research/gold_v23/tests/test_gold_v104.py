import tempfile
import unittest
from datetime import datetime,timezone
from pathlib import Path
from unittest.mock import patch
from research.gold_v23.live_context import PublishedContext
from research.gold_v23.lifecycle_analytics import LifecycleMetrics as Metrics
from research.gold_v23.backtest_features import NativeAdapter
from research.gold_v23.historical_backtest import Bar
from research.gold_v23.arbitration import FAMILIES

class EvidenceTests(unittest.TestCase):
    def test_daily_available_then_stale(self):
        at=int(datetime(2026,12,15,tzinfo=timezone.utc).timestamp())
        with tempfile.TemporaryDirectory() as folder:
            source=PublishedContext(Path(folder)/"macro.json")
            data=dict(status="ready",observed_at=at,macro_history=dict(source="fred_daily_as_observed",
                series={"DGS2":[dict(date="2026-12-14",value=4.1)]}))
            source.refresh(lambda **kw:{"short_yield":data})
            source=PublishedContext(source.path)
            self.assertIsNone(source.view(at-1)["DGS2"])
            self.assertEqual(source.view(at)["DGS2"]["frequency"],"daily")
            self.assertIsNone(source(at).us2y)
            self.assertIsNone(source.view(at+22201)["DGS2"])
            source.refresh(lambda **kw:{"short_yield":dict(status="unavailable")})
            self.assertEqual(source.view(at+1)["DGS2"]["available_at"],at)
            self.assertTrue(source.failed)

    def test_fresh_daily_consensus_is_separate(self):
        at=int(datetime(2026,12,15,tzinfo=timezone.utc).timestamp())
        with tempfile.TemporaryDirectory() as folder:
            source=PublishedContext(Path(folder)/"macro.json")
            series=[dict(date=f"2026-12-{i:02d}",value=4+i/100) for i in (7,8,9,10,11,14)]
            source.refs={"yields":dict(status="ready",observed_at=at,macro_history=dict(
                source="fred_daily_as_observed",series={"DGS10":series,"DFII10":series}))}
            self.assertEqual(source(at).daily_bias,-1)
            self.assertIsNone(source(at).us10y)
            self.assertIsNone(source(at-1).daily_bias)
            self.assertIsNone(source(at+22201).daily_bias)

    def test_actual_short_yield_parser(self):
        from research.gold_v23.live_context import collect_published
        def reader(url):
            if "DGS2&" in url:return "observation_date,DGS2\n2023-01-04,4.3\n"
            raise TimeoutError()
        refs=collect_published(reader=reader)
        self.assertEqual(refs["short_yield"]["macro_history"]["series"]["DGS2"][0]["value"],4.3)
        self.assertEqual(refs["cpi_release"]["status"],"unavailable")

    def test_independent_short_window(self):
        bars=tuple(Bar(1796000100+i*300,100,102,99,100+i%2,20) for i in range(110))
        a=NativeAdapter()
        self.assertFalse(a.available(FAMILIES[0],bars))
        self.assertTrue(a.available(FAMILIES[2],bars))
        self.assertTrue(a.available(FAMILIES[3],bars))
        self.assertFalse(a.available(FAMILIES[4],bars))

    def test_dispatch_not_evaluation(self):
        metrics=Metrics()
        metrics.observe(dict(lifecycle="closed"),started=1,finished=2)
        r=metrics.observe(dict(family_evaluations=[]),started=2,finished=14,evaluation_end=3)
        self.assertEqual(r["reentry_evaluation_seconds"],1)


class SignalOwnershipTests(unittest.TestCase):
    def setUp(self):
        import test_demo_execution
        self.fx=test_demo_execution.BridgeTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.j=self.fx.journal()

    def terminal_no_fill(self):
        from research.gold_v23.execution_contract import EntryReceipt
        j=self.j;fx=self.fx;s=fx.flat()
        r=fx.propose(j)
        self.assertEqual(fx.send(j,r,s)["status"],"acknowledged")
        receipt=EntryReceipt(fx.scope,r["command_id"],333,True,0,None,None)
        self.assertEqual(j.observe(s,receipt,now=s.at)["status"],"terminal_no_fill")
        return r["command_id"]

    def test_restart_duplicate_and_revision(self):
        from dataclasses import replace
        cid=self.terminal_no_fill();fx=self.fx
        self.assertEqual(fx.propose(fx.journal())["status"],"duplicate_signal")
        c=fx.c
        revised=replace(c,setup=replace(c.setup,setup_id="confirmed-pivot-B"))
        result=fx.propose(fx.journal(),revised)
        self.assertEqual(result["status"],"prepared")
        self.assertNotEqual(result["command_id"],cid)

    def test_never_attempted_reuses_id(self):
        fx=self.fx;r=fx.propose(self.j)
        self.j.cancel_reserved(r["command_id"])
        self.assertEqual(fx.propose(fx.journal())["command_id"],r["command_id"])

    def test_racing_journals(self):
        from concurrent.futures import ThreadPoolExecutor
        import threading
        fx=self.fx
        barrier=threading.Barrier(2)
        def reserve(j):
            barrier.wait(timeout=5)
            return fx.propose(j)["status"]
        with ThreadPoolExecutor(2) as pool:
            results=list(pool.map(reserve,[self.j,fx.journal()]))
        self.assertEqual(results.count("prepared"),1)
        self.assertTrue(set(results)<={"prepared","duplicate_signal","owned_or_unresolved"})

    def test_same_candle_different_family(self):
        from test_independent_strategy_matrix import scenarios
        self.terminal_no_fill()
        other=list(scenarios())[1]
        self.assertEqual(other.features.boundary,self.fx.c.features.boundary)
        self.assertEqual(self.fx.propose(self.fx.journal(),other)["status"],"prepared")

    def test_confirmed_closure_reselect_and_fractional_bounds(self):
        from dataclasses import replace
        from test_independent_strategy_matrix import scenarios
        fx=self.fx
        snap,receipt,observed=fx.owned(self.j)
        self.assertEqual(observed["status"],"owned_open")
        now=snap.at+1
        flat=replace(fx.flat(now=now),observed_at=now+.625)
        self.assertEqual(self.j.observe(flat,now=now)["status"],"flat_attribution_unverified")
        self.j=fx.journal()
        row=self.j.report()["closed"][0]
        self.assertEqual(row["accounting_backlog"]["upper_bound"],now+.625)
        self.assertEqual(row["closed_observed_at"],now+.625)
        self.assertEqual(fx.propose(self.j,replace(fx.c,features=replace(fx.c.features,as_of=now)),s=flat)["status"],"duplicate_signal")
        c=list(scenarios())[1]
        other=replace(c,features=replace(c.features,as_of=now))
        self.assertEqual(fx.propose(self.j,other)["status"],"prepared")
        self.assertEqual(len(self.j.accounting_pending(now=now+1)),1)

    def test_boundary_change_expires_unattempted_entry(self):
        from dataclasses import replace
        fx=self.fx;c=fx.c;end=c.features.boundary+300
        c=replace(c,features=replace(c.features,as_of=end-1))
        r=fx.propose(self.j,c)
        self.assertEqual(r["status"],"prepared")
        self.assertEqual(self.j.expire_unattempted(now=end)["status"],"expired_unattempted_reservation")
        self.assertIsNone(fx.owner(self.j))


class TapeRetentionTests(unittest.TestCase):
    def test_long_session_cannot_certify_expired_intervals(self):
        from contextlib import closing
        from research.gold_v23.execution_contract import Scope
        from research.gold_v23.live_tape import Tape
        with tempfile.TemporaryDirectory() as folder:
            tape=Tape(Path(folder)/"v23-tape-test.sqlite",Scope("12345",777))
            start=86400*1000000
            sid=tape.start(start)
            for t in (start,start*6):
                tape.record(sid,dict(type="trades",sy="XAUTUSD",t=t,ts=t,p="3000",s="1"),t)
            with closing(tape.connect(True)) as db:
                self.assertEqual(db.execute("SELECT trade_us FROM prints").fetchall(),[(start*6,)])
                self.assertEqual(db.execute("SELECT start_us FROM sessions").fetchone()[0],start*2)


class FinalAcceptance(unittest.TestCase):
    def setUp(self):
        import test_demo_execution
        self.fx=test_demo_execution.BridgeTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def test_frozen_client_preserves_both_bounds_and_cursor(self):
        from research.gold_v23.historical_recovery import BoundedReader,QueryBudget
        from unittest.mock import Mock
        class Frozen:
            _request=Mock(return_value={"result":[]})
            def fills_page(self,product_id,after=None,*,start_time_us=None):
                raise AssertionError("unbounded")
        b=Frozen();budget=QueryBudget(max_requests=1)
        r=BoundedReader(b,budget)
        r.fills_page(777,"cursor",start_time_us=1000000,end_time_us=2111111)
        b._request.assert_called_once_with("GET","/v2/fills",auth=True,envelope=True,
            params={"product_ids":"777","page_size":50,"start_time":1000000,
                    "end_time":2111111,"after":"cursor"})
        self.assertEqual(budget.remaining,0)

    def test_read_type_error_does_not_issue_second_call(self):
        from research.gold_v23.historical_recovery import BoundedReader,QueryBudget
        from unittest.mock import Mock
        b=Mock();b.fills_page.side_effect=TypeError("read")
        with self.assertRaises(TypeError):
            BoundedReader(b,QueryBudget()).fills_page(777,None,start_time_us=1,end_time_us=2)
        b._request.assert_not_called()
        self.assertEqual(b.fills_page.call_count,1)

    def test_confirmed_swing_can_qualify_both_sides(self):
        from types import SimpleNamespace as N
        from research.gold_v23 import backtest_features as bf,swing_continuation as sw
        for s in (1,-1):
            adapter=bf.NativeAdapter()
            x=N(atr=1,ema9=100-s,ema21=100-2*s,adx5=26,prior_macd=s,macd=2*s,
                pivots=[(1,s,100-3*s),(2,-s,100-6*s),(3,s,100-.5*s)])
            adapter.context=lambda bars:x
            adapter.available=lambda *args:True
            adapter.regime=lambda *args:"trend"
            bars=[N(close=100-s,low=98,high=102),N(close=100)]
            c=N(half_spread_bps=1)
            self.assertFalse(adapter.signals(sw.FAMILY,bars,c))
            x.pivots.append((4,-s,100-3*s))
            setup=next(z.setup for z in adapter.signals(sw.FAMILY,bars,c) if z.setup.side==s)
            self.assertEqual(setup.swing_revision,4)
            p=sw.plan(setup,tick=.01,contract_units=.001,risk_budget_usd=10,
                      max_contracts=10000,costs_per_unit=.3)
            self.assertIsNotNone(p)
            self.assertAlmostEqual(p.stop,100-3.3*s)
            self.assertAlmostEqual(p.target,100+7.75*s)

    def test_preflight_failure_and_ambiguous_write_are_distinct(self):
        from research.gold_v23.legacy_demo_transport import LegacyDemoTransport
        from unittest.mock import Mock
        fx=self.fx;j=fx.journal();snap=fx.flat();cid=fx.propose(j)["command_id"]
        t=object.__new__(LegacyDemoTransport);t.scope=fx.scope;t._broker=Mock()
        t.account_product_check=Mock(side_effect=[TimeoutError(),None,None])
        t._broker._request.side_effect=TimeoutError()
        def go():
            return t.dispatch(fx.journal(),cid,snapshot=snap,now=snap.at,modes=fx.modes,enabled=True)
        self.assertFalse(go()["transport_attempted"])
        t._broker._request.assert_not_called()
        self.assertEqual(go()["status"],"unknown")
        self.assertEqual(go()["status"],"already_recorded_or_missing")
        self.assertEqual(t._broker._request.call_count,1)

    def test_invalid_history_cannot_block_flat_or_unlock_pending(self):
        from contextlib import closing
        fx=self.fx;j=fx.journal()
        with closing(j.connect()) as db,db:
            db.execute("INSERT INTO closed VALUES(?,?)",("a"*32,"{"))
            db.execute("INSERT INTO closed VALUES(?,?)",("b"*32,'{"review":42}'))
        warnings=[]
        self.assertEqual(j.recovery_memory(warnings).reviews,())
        self.assertTrue(warnings)
        self.assertEqual(j.accounting_pending(now=fx.flat().at),())
        self.assertEqual(fx.propose(j)["status"],"prepared")
        self.assertEqual(fx.propose(fx.journal())["status"],"duplicate_signal")
