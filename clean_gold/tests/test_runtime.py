"""Offline runtime configuration and scheduling regression."""
import unittest
from datetime import datetime,timezone
from decimal import Decimal
from clean_gold.runtime_config import RuntimeConfig
from clean_gold.scheduler import Scheduler,latest_bar
from clean_gold.runtime import Runtime

class ScannerStub:
    def __init__(self):self.calls=[]
    def scan(self,start,end):
        self.calls.append((start,end));return {"status":"preview"}

class RuntimeTests(unittest.TestCase):
    def test_defaults(self):
        c=RuntimeConfig("123",456)
        self.assertEqual(c.risk_fraction,Decimal(".01"))
        self.assertEqual(c.execution_frame,"1m")
    def test_invalid_account(self):
        with self.assertRaises(ValueError):RuntimeConfig("abc",456)
    def test_invalid_leverage(self):
        with self.assertRaises(ValueError):RuntimeConfig("123",456,leverage=21)
    def test_invalid_frame(self):
        with self.assertRaises(ValueError):RuntimeConfig("123",456,execution_frame="2m")
    def test_completed_bar(self):
        a,b=latest_bar(datetime(2026,12,21,14,36,15,tzinfo=timezone.utc),"5m")
        self.assertEqual((a.minute,b.minute),(30,35))
    def test_duplicate(self):
        s=ScannerStub();q=Scheduler(s,"1m")
        t=datetime(2026,12,21,14,31,tzinfo=timezone.utc)
        self.assertEqual(q.tick(t)["status"],"preview")
        self.assertEqual(q.tick(t)["status"],"already_scanned")
        self.assertEqual(len(s.calls),1)
    def test_outside(self):
        s=ScannerStub();q=Scheduler(s,"1m")
        self.assertEqual(q.tick(datetime(2026,12,21,17,30,tzinfo=timezone.utc))["status"],"outside_session")
        self.assertFalse(s.calls)
    def test_runtime_step(self):
        s=ScannerStub();q=Scheduler(s,"1m")
        r=Runtime(q,clock=lambda:datetime(2026,12,21,14,31,tzinfo=timezone.utc))
        self.assertEqual(r.step()["status"],"preview")
        r.stop();self.assertTrue(r.stop_event.is_set())
    def test_invalid_interval(self):
        with self.assertRaises(ValueError):Runtime(None,interval=0)
