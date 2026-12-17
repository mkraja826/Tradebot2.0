"""Public forward tape tests; no real sockets or account clients."""
import unittest,tempfile,asyncio,threading,json
from pathlib import Path
from dataclasses import replace
from contextlib import closing
from research.gold_v23.live_tape import Tape,observe,URL
from research.gold_v23.execution_contract import Scope
from research.gold_v23.historical_backtest import Bar
from research.gold_v23.backtest_features import vwap_at

class TapeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"v23-tape-fixture.sqlite";self.scope=Scope("12345",777)
        self.t=Tape(self.path,self.scope);self.b=Bar(216000,100,102,99,101,10)
        self.sid=self.t.start(215999000000)
    def put(self,t,p,q):
        m=dict(type="trades",sy="XAUTUSD",t=t,ts=t+1000,p=str(p),s=str(q))
        self.t.record(self.sid,m,t+2000)
    def complete(self):
        for i,(p,q) in enumerate(((100,2),(102,3),(99,1),(101,4))):self.put(216001000000+i*1000000,p,q)
        self.t.progress(self.sid,216301000000)
    def test_exact_volume_ohlc_and_actual_unit_vwap(self):
        self.complete();b=self.t.attach((self.b,),contract_units=.001)[0]
        self.assertIsNotNone(b.prints)
        self.assertAlmostEqual(sum(t.units for t in b.prints),.01)
        v=vwap_at((b,),b.start,b.end)
        self.assertAlmostEqual(v.value,(200+306+99+404)/10)
    def test_restart_preserves_certified_history(self):
        self.complete();self.t=Tape(self.path,self.scope)
        self.assertIsNotNone(self.t.attach((self.b,),contract_units=.001)[0].prints)
        with closing(self.t.connect(True)) as db:self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")
    def test_missing_duplicate_and_volume_mismatch_are_unknown(self):
        self.put(216001000000,100,2);self.t.progress(self.sid,216301000000)
        self.assertIsNone(self.t.attach((self.b,),contract_units=.001)[0].prints)
        self.t=Tape(self.path.with_name("v23-tape-duplicate.sqlite"),self.scope)
        self.sid=self.t.start(215999000000)
        self.put(216001000000,100,2)
        self.put(216001000000,100,2)
        for i,(p,q) in enumerate(((102,3),(99,1),(101,4))):self.put(216002000000+i*1000000,p,q)
        self.t.progress(self.sid,216301000000)
        # Duplicate deliveries are not silently deduplicated as though trades had IDs.
        self.assertIsNone(self.t.attach((self.b,),contract_units=.001)[0].prints)
    def test_ohlc_mismatch_is_unknown_even_if_total_matches(self):
        self.complete()
        self.assertIsNone(self.t.attach((replace(self.b,high=103),),contract_units=.001)[0].prints)
    def test_disconnect_does_not_bridge_missing_intervals(self):
        self.complete();self.t.progress(self.sid,216310000000,ended=True)
        self.t.start(216320000000)
        b=Bar(216300,101,101,101,101,0)
        self.assertIsNone(self.t.attach((b,),contract_units=.001)[0].prints)
    def test_disconnect_does_not_invent_confirmed_coverage(self):
        self.t.progress(self.sid,216100000000)
        self.t.end(self.sid)
        self.t.end(self.sid)
        with closing(self.t.connect(True)) as db:
            self.assertEqual(db.execute("SELECT through_us,ended FROM sessions WHERE id=?",(self.sid,)).fetchone(),(216100000000,1))
        self.assertIsNone(self.t.attach((Bar(216000,100,100,100,100,0),),contract_units=.001)[0].prints)
    def test_incomplete_overlap_does_not_mask_certified_session(self):
        self.complete()
        expected=self.t.attach((self.b,),contract_units=.001)[0].prints
        self.sid=self.t.start(215999500000)
        self.put(216001000000,100,2)
        self.t.progress(self.sid,216301000000)
        self.assertEqual(self.t.attach((self.b,),contract_units=.001)[0].prints,expected)
    def test_conflicting_certified_sessions_remain_unknown(self):
        self.complete()
        self.sid=self.t.start(215999500000)
        for i,(p,q) in enumerate(((100,3),(102,2),(99,1),(101,4))):self.put(216001000000+i*1000000,p,q)
        self.t.progress(self.sid,216301000000)
        self.assertIsNone(self.t.attach((self.b,),contract_units=.001)[0].prints)
    def test_partial_sessions_never_joined(self):
        self.put(216001000000,100,2)
        self.put(216002000000,102,3)
        self.t.end(self.sid)
        self.sid=self.t.start(216002500000)
        self.put(216003000000,99,1)
        self.put(216004000000,101,4)
        self.t.progress(self.sid,216301000000)
        self.assertIsNone(self.t.attach((self.b,),contract_units=.001)[0].prints)
    def test_zero_trades_requires_full_session_and_flat_zero_volume_candle(self):
        self.t.progress(self.sid,216301000000)
        b=Bar(216000,100,100,100,100,0)
        self.assertEqual(self.t.attach((b,),contract_units=.001)[0].prints,())
        self.assertIsNone(self.t.attach((self.b,),contract_units=.001)[0].prints)
    def test_foreign_scope_and_bad_trade_cannot_enter(self):
        with self.assertRaises(ValueError):Tape(self.path,Scope("999",777))
        for change in (dict(sy="BTCUSD"),dict(t=True),dict(p="NaN"),dict(s=0),dict(ts=216000000000)):
            d=dict(type="trades",sy="XAUTUSD",t=216001000000,ts=216001001000,p="100",s="2");d.update(change)
            with self.assertRaises((ValueError,ArithmeticError)):self.t.record(self.sid,d,216001002000)
        with closing(self.t.connect(True)) as db:self.assertEqual(db.execute("SELECT count(*) FROM prints").fetchone()[0],0)
    def test_extreme_trade_volatility_can_be_certified(self):
        self.put(216001000000,100,.25);self.put(216002000000,100000,.5);self.put(216003000000,.01,.25)
        self.t.progress(self.sid,216301000000)
        b=Bar(216000,100,100000,.01,.01,1)
        self.assertIsNotNone(self.t.attach((b,),contract_units=.001)[0].prints)

class SocketTests(unittest.IsolatedAsyncioTestCase):
    async def test_demo_only_subscription_and_cancel_marks_session(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        tape=Tape(Path(tmp.name)/"v23-tape-socket.sqlite",Scope("12345",777))
        stop=threading.Event();sent=[];args=[];i=0
        class Socket:
            async def send(self,raw):sent.append(json.loads(raw))
            async def recv(self):
                nonlocal i
                i+=1
                if i==1:return json.dumps(dict(type="subscriptions",channels=[dict(name="trades",symbols=["XAUTUSD"])]))
                stop.set();return json.dumps(dict(type="trades",sy="XAUTUSD",p="100",s="2",t=216001000000,ts=216001001000))
        class Connection:
            async def __aenter__(self):return Socket()
            async def __aexit__(self,*a):pass
        def connect(url,**kw):args.append((url,kw));return Connection()
        times=iter((216000000000000,216001002000000,216001003000000))
        await observe(tape,stop,connect=connect,clock=lambda:next(times))
        self.assertEqual(args[0][0],URL)
        self.assertEqual(sent,[dict(type="subscribe",payload=dict(channels=[dict(name="trades",symbols=["XAUTUSD"])]))])
        with closing(tape.connect(True)) as db:
            self.assertEqual(db.execute("SELECT ended FROM sessions").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT count(*) FROM prints").fetchone()[0],1)
