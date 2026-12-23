"""Demo submission contract tests; synthetic broker only."""
import unittest
from datetime import date
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from clean_gold.demo_execution import DemoExecution
from clean_gold.demo_reader import DemoReader
from clean_gold.execution_ledger import ExecutionLedger
from clean_gold.normalization import normalize

class DemoExecutionTests(unittest.TestCase):
    def setUp(self):
        t=TemporaryDirectory();self.addCleanup(t.cleanup)
        self.ledger=ExecutionLedger(Path(t.name)/"orders.db")
        self.reader=object.__new__(DemoReader)
        self.snapshot=normalize(environment="delta_india_demo",expected_account_id="123",account_id="123",product_id=456,symbol="XAUTUSD",equity=1000,available_margin=900,mark=2000,tick_size=".1",contract_size=".01",lot_step=1,min_lots=1,signed_size=0,leverage=20)
        self.reader.snapshot=lambda **kw:self.snapshot
        self.cid="cg-20261221";self.day=date(2026,12,21)
        self.intent=dict(scope="demo",symbol="XAUTUSD",status="planned",product_id=456,side="buy",size=2,client_order_id=self.cid,reference_price="2000",stop_loss="1990",take_profit="2030")
        self.row=dict(product_id=456,side="buy",size=2,client_order_id=self.cid,reduce_only=False,id=1,state="closed",unfilled_size=0,average_fill_price="2000")
        from unittest.mock import Mock
        self.reader._broker=Mock()
        self.reader._broker.submit_bracket.return_value=self.row
        self.reader.lookup=lambda cid:self.row
        self.engine=DemoExecution(self.reader,self.ledger)
    def submit(self):return self.engine.submit(self.day,self.intent,leverage=20,lot_step=1,min_lots=1)
    def test_submit(self):
        self.assertEqual(self.submit().filled,2)
        wire,cid=self.reader._broker.submit_bracket.call_args.args
        self.assertEqual((wire.stop_loss,wire.take_profit,cid),("1990","2030",self.cid))
    def test_duplicate(self):
        self.submit();self.submit()
        self.assertEqual(self.reader._broker.submit_bracket.call_count,1)
    def test_timeout(self):
        self.reader._broker.submit_bracket.side_effect=TimeoutError
        with self.assertRaises(TimeoutError):self.submit()
        self.assertEqual(self.ledger.get(self.cid)["state"],"uncertain")
        self.assertEqual(self.engine.recover(self.cid).filled,2)
    def test_wrong_scope(self):
        self.intent["scope"]="live"
        with self.assertRaises(ValueError):self.submit()
        self.reader._broker.submit_bracket.assert_not_called()
    def test_wrong_reader(self):
        with self.assertRaises(ValueError):DemoExecution(object(),self.ledger)
