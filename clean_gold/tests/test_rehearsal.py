"""End-to-end rehearsal tests with no network."""
import unittest
from datetime import datetime,timezone
from tempfile import TemporaryDirectory
from pathlib import Path
from types import SimpleNamespace
from clean_gold.rehearsal import Rehearsal
from clean_gold.offline_execution import OfflineExecution,SimulatedBroker
from clean_gold.execution_ledger import ExecutionLedger
from clean_gold.normalization import normalize

class RehearsalTests(unittest.TestCase):
    def setUp(self):
        t=TemporaryDirectory();self.addCleanup(t.cleanup)
        self.broker=SimulatedBroker()
        self.execution=OfflineExecution(ExecutionLedger(Path(t.name)/"orders.db"),self.broker)
        self.snapshot=normalize(environment="delta_india_demo",expected_account_id="123",account_id="123",product_id=456,symbol="XAUTUSD",equity=1000,available_margin=900,mark=2000,tick_size=".1",contract_size=".01",lot_step=1,min_lots=1,signed_size=0,leverage=20)
        self.intent=dict(scope="demo",symbol="XAUTUSD",status="planned",product_id=456,side="buy",size=2,client_order_id="cg-20261221",ny_date="2026-12-21",reference_price="2000",stop_loss="1990",take_profit="2030")
        self.scheduler=SimpleNamespace(tick=lambda now:self.intent)
        self.rehearsal=Rehearsal(self.scheduler,self.execution,lambda:self.snapshot)
        self.now=datetime(2026,12,21,14,31,tzinfo=timezone.utc)
    def test_planned(self):
        self.assertEqual(self.rehearsal.tick(self.now)["status"],"simulated_acknowledgement")
    def test_duplicate(self):
        self.rehearsal.tick(self.now);self.rehearsal.tick(self.now)
        self.assertEqual(self.broker.submissions,1)
    def test_no_signal(self):
        self.scheduler.tick=lambda now:{"status":"no_direction"}
        self.assertEqual(self.rehearsal.tick(self.now)["status"],"no_direction")
        self.assertEqual(self.broker.submissions,0)
    def test_reject_nonoffline(self):
        with self.assertRaises(ValueError):Rehearsal(self.scheduler,object(),lambda:self.snapshot)
