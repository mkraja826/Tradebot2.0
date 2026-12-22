"""Durable demo execution ledger regression tests; no network."""
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from clean_gold.execution_ledger import ExecutionLedger

class ExecutionLedgerTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"orders.sqlite"
        self.ledger=ExecutionLedger(self.path)
        self.day=date(2026,12,21)
        self.cid="cg-20261221"
        self.payload=dict(product_id=456,side="buy",client_order_id=self.cid,reduce_only=False,size=4)
    def row(self,**changes):
        r=dict(self.payload,id=789,state="closed",unfilled_size=0,average_fill_price="2000.25")
        r.update(changes);return r
    def reserve(self):
        return self.ledger.reserve(self.day,self.payload)
    def test_reservation(self):
        self.assertTrue(self.reserve())
        self.assertEqual(self.ledger.get(self.cid)["state"],"reserved")
    def test_duplicate_reservation(self):
        self.reserve();self.assertFalse(self.reserve())
    def test_restart_claim(self):
        self.reserve();self.assertTrue(self.ledger.claim(self.cid))
        other=ExecutionLedger(self.path)
        self.assertEqual(other.get(self.cid)["state"],"uncertain")
        self.assertFalse(other.claim(self.cid))
    def test_acknowledgement(self):
        self.reserve();self.ledger.claim(self.cid)
        self.assertEqual(self.ledger.record(self.cid,self.row()).filled,4)
        self.assertEqual(ExecutionLedger(self.path).get(self.cid)["order_id"],789)
    def test_unclaimed(self):
        self.reserve()
        with self.assertRaises(ValueError):self.ledger.record(self.cid,self.row())
    def test_partial_progress(self):
        self.reserve();self.ledger.claim(self.cid)
        self.ledger.record(self.cid,self.row(state="open",unfilled_size=2))
        self.assertEqual(self.ledger.record(self.cid,self.row()).filled,4)
    def test_fill_regression(self):
        self.reserve();self.ledger.claim(self.cid)
        self.ledger.record(self.cid,self.row(state="open",unfilled_size=2))
        with self.assertRaises(ValueError):self.ledger.record(self.cid,self.row(state="open",unfilled_size=3))
    def test_order_id_change(self):
        self.reserve();self.ledger.claim(self.cid)
        self.ledger.record(self.cid,self.row())
        with self.assertRaises(ValueError):self.ledger.record(self.cid,self.row(id=790))
    def test_terminal_change(self):
        self.reserve();self.ledger.claim(self.cid)
        self.ledger.record(self.cid,self.row())
        with self.assertRaises(ValueError):self.ledger.record(self.cid,self.row(state="open"))
    def test_wrong_date(self):
        with self.assertRaises(ValueError):self.ledger.reserve(date(2026,12,22),self.payload)
