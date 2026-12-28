import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

from clean_gold.indicators import Candle
from clean_gold.v42 import classify, volumatic, STRATEGY
from clean_gold.v42_exit import EmergencyExit
from clean_gold.execution_ledger import ExecutionLedger
from clean_gold.autonomous_runtime import AutonomousRuntime

NOW = datetime(2026,12,28,14,0,tzinfo=timezone.utc)
OPEN = NOW - timedelta(minutes=1)
CID = "cg-20261228140000"

def candles(end, step, values):
    return [Candle(end - timedelta(minutes=step*(len(values)-1-i)),v+0.2,v-0.2,v)
            for i,v in enumerate(values)]

def frames(bull=True):
    values = list(range(100,200)) if bull else list(range(200,100,-1))
    return {key:candles(OPEN - timedelta(minutes=delta),step,values)
            for key,step,delta in (("15m",15,14),("1h",60,59),("4h",240,119))}

class SignalTests(unittest.TestCase):
    def test_state_and_future_candle(self):
        rising = candles(NOW,5,list(range(100,350)))
        falling = candles(NOW,5,list(range(350,100,-1)))
        self.assertEqual(volumatic(rising,NOW),("long",None))
        self.assertEqual(volumatic(falling,NOW),("short",None))
        future = Candle(NOW+timedelta(minutes=5),1000,1,1)
        self.assertEqual(volumatic(rising+[future],NOW),volumatic(rising,NOW))

    def test_stale_and_gap(self):
        data = candles(NOW,5,list(range(100,350)))
        self.assertIsNone(volumatic(data,NOW+timedelta(minutes=5)))
        self.assertIsNone(volumatic(data[:-2]+data[-1:],NOW))
        self.assertIsNone(volumatic(data[:10],NOW))

    def test_fresh_confirmation(self):
        data = candles(NOW,5,[100.0]*235+[120.0]*15)
        found = False
        for i in range(45,len(data)):
            cutoff = data[i].close_time
            signal = volumatic(data,cutoff)
            if signal and signal[1]:
                found = True
                self.assertIsNone(volumatic(data,cutoff+timedelta(minutes=1))[1])
        self.assertTrue(found)

    def test_entry_and_exit_matrix(self):
        cases = [
            (True,("long","long"),0,("entry_agreement","long")),
            (False,("short","short"),0,("entry_agreement","short")),
            (True,("long",None),0,("no_agreement",None)),
            (True,("short","short"),0,("no_agreement",None)),
            (True,("short",None),7,("hold",None)),
            (False,("short",None),7,("emergency_exit_ready","long")),
            (False,("long",None),-7,("hold",None)),
            (True,("long",None),-7,("emergency_exit_ready","short")),
        ]
        for bullish,v,qty,expected in cases:
            with self.subTest(expected=expected),patch("clean_gold.v42.volumatic",return_value=v):
                self.assertEqual(classify(frames(bullish),[],OPEN,NOW,qty),expected)

    def test_neutral_is_not_missing_data(self):
        f = frames()
        f["1h"] = frames(False)["1h"]
        f["4h"] = candles(f["4h"][-1].close_time,240,[100.0]*100)
        with patch("clean_gold.v42.volumatic",return_value=("short",None)):
            self.assertEqual(classify(f,[],OPEN,NOW,8),("emergency_exit_ready","long"))
            f["4h"] = []
            self.assertEqual(classify(f,[],OPEN,NOW,8),("data_unavailable",None))

class ExitTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.ledger = ExecutionLedger(self.temp.name+"/ledger.sqlite")
        self.payload = dict(product_id=1,side="buy",size=7,client_order_id=CID,
            order_type="market_order",reduce_only=False,strategy=STRATEGY)
        self.entry = dict(self.payload,id=100,state="closed",unfilled_size=0,average_fill_price="3500")
        self.ledger.reserve(NOW.date(),self.payload)
        self.ledger.claim(CID)
        self.ledger.record(CID,self.entry)
        self.qty = 7
        self.calls = []
        self.orders = []
        self.fills = [dict(order_id=100,side="buy",size=7)]
        self.close_order = None
        self.failure = False
        self.config = SimpleNamespace(leverage=20,lot_step=1,min_lots=1)
        broker = SimpleNamespace(order=lambda _:self.close_order,submit_emergency_close=self.send)
        self.reader = SimpleNamespace(_broker=broker,snapshot=lambda **_:SimpleNamespace(
            signed_size=self.qty,flat=self.qty==0,product_id=1),lookup=lambda _:self.entry,
            complete_fill_observation=lambda **_:self.fills,complete_order_observation=lambda:self.orders)
        self.engine = EmergencyExit(self.reader,self.ledger,self.config)
        self.decision = dict(status="emergency_exit_ready",strategy=STRATEGY,product_id=1,signed_size=7)
    def send(self,payload):
        self.calls.append(payload)
        if self.failure:
            raise TimeoutError()
        self.close_order = dict(payload,id=101,state="closed",unfilled_size=0,average_fill_price="3499")
        return self.close_order
    def test_reduce_only_and_restart_dedup(self):
        r = self.engine.submit(self.decision)
        self.assertEqual(r["status"],"emergency_submission_processed")
        self.assertTrue(self.calls[0]["reduce_only"])
        self.assertEqual((self.calls[0]["side"],self.calls[0]["size"]),("sell",7))
        restarted = EmergencyExit(self.reader,self.ledger,self.config)
        self.assertFalse(restarted.reconcile())
        restarted.submit(self.decision)
        self.assertEqual(len(self.calls),1)
        self.qty = 0
        self.orders = [{"id":4}]
        self.assertFalse(restarted.reconcile())
        self.orders = []
        self.assertTrue(restarted.reconcile())
    def test_timeout_never_resends(self):
        self.failure = True
        self.assertEqual(self.engine.submit(self.decision)["status"],"emergency_submission_uncertain")
        restarted = EmergencyExit(self.reader,self.ledger,self.config)
        self.assertFalse(restarted.reconcile())
        restarted.submit(self.decision)
        self.assertEqual(len(self.calls),1)
    def test_foreign_fill_blocks(self):
        self.fills.append(dict(order_id=101,side="sell",size=1))
        self.assertEqual(self.engine.submit(self.decision)["status"],"emergency_ownership_unverified")
        self.assertFalse(self.calls)
    def test_changed_position_blocks(self):
        self.qty = 6
        self.assertEqual(self.engine.submit(self.decision)["status"],"emergency_position_changed")
        self.assertFalse(self.calls)
    def test_legacy_owner_blocks(self):
        import json
        with self.ledger.db() as c:
            p = dict(self.payload)
            del p["strategy"]
            c.execute("UPDATE demo_orders SET payload=? WHERE client_id=?",(json.dumps(p),CID))
        self.assertEqual(self.engine.submit(self.decision)["status"],"emergency_ownership_unverified")
        self.assertFalse(self.calls)
    def test_dry_run_cannot_submit(self):
        execution=SimpleNamespace(ledger=self.ledger)
        coordinator=AutonomousRuntime(SimpleNamespace(tick=lambda _:self.decision),execution,
            self.config,submission_enabled=False,emergency_exit=self.engine)
        self.assertEqual(coordinator.tick(NOW)["status"],"emergency_decision_ready")
        self.assertFalse(self.calls)

if __name__ == "__main__":
    unittest.main()
