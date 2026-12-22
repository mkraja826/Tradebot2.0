"""Integrated offline execution lifecycle tests."""
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from clean_gold.offline_execution import OfflineExecution,SimulatedBroker
from clean_gold.execution_ledger import ExecutionLedger
from clean_gold.normalization import normalize
from clean_gold.demo_order import bracket_payload

class OfflineExecutionTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"orders.sqlite"
        self.ledger=ExecutionLedger(self.path)
        self.broker=SimulatedBroker()
        self.engine=OfflineExecution(self.ledger,self.broker)
        self.day=date(2026,12,21)
        self.cid="cg-20261221"
        self.intent=dict(scope="demo",symbol="XAUTUSD",status="planned",product_id=456,side="buy",
            size=2,client_order_id=self.cid,reference_price="2000",stop_loss="1990",take_profit="2030")
        self.snapshot=normalize(environment="delta_india_demo",expected_account_id="123",account_id="123",
            product_id=456,symbol="XAUTUSD",equity=1000,available_margin=900,mark=2000,
            tick_size=".1",contract_size=".01",lot_step=1,min_lots=1,signed_size=0,leverage=20)
    def execute(self):
        return self.engine.execute(self.day,self.intent,self.snapshot)
    def test_submission(self):
        self.assertEqual(self.execute().state,"pending")
        self.assertEqual(self.broker.submissions,1)
    def test_duplicate(self):
        self.assertEqual(self.execute(),self.execute())
        self.assertEqual(self.broker.submissions,1)
    def test_restart(self):
        first=self.execute()
        other=OfflineExecution(ExecutionLedger(self.path),self.broker)
        self.assertEqual(other.recover(self.cid),first)
    def test_interrupted_before_submit(self):
        self.ledger.reserve(self.day,bracket_payload(self.intent,self.snapshot))
        self.ledger.claim(self.cid)
        self.assertIsNone(self.execute())
        self.assertEqual(self.broker.submissions,0)
    def test_interrupted_after_submit(self):
        p=bracket_payload(self.intent,self.snapshot)
        self.ledger.reserve(self.day,p);self.ledger.claim(self.cid)
        self.broker.submit(p)
        self.assertEqual(self.execute().state,"pending")
        self.assertEqual(self.broker.submissions,1)
    def test_fill_update(self):
        self.execute()
        self.broker.orders[self.cid].update(state="closed",unfilled_size=0,average_fill_price="2000")
        self.assertEqual(self.engine.recover(self.cid).filled,2)
    def test_unknown_order(self):
        self.assertIsNone(self.engine.recover("missing"))
    def test_non_simulated_broker(self):
        with self.assertRaises(ValueError):OfflineExecution(self.ledger,object())
