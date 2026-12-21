import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch,Mock
from research.gold_v23.decision_evidence import Observer,Store


class Isolation(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.s=Store(Path(td.name)/"private"/"db",reserve=0)
        self.e=dict(observed_at=12,status="test")

    def test_stalled_storage_saturation_and_termination(self):
        gate=threading.Event()
        entered=threading.Event()
        def slow(row):
            entered.set()
            gate.wait(3)
        with patch.object(self.s,"append",side_effect=slow):
            o=Observer(self.s)
            o.start()
            try:
                o.offer(self.e,{})
                self.assertTrue(entered.wait(2))
                for _ in range(100):health=o.offer(self.e,{})
                self.assertEqual((health["queued"],health["dropped"]),(2,98))
                self.assertEqual(health["drop_reason"],"queue_full")
            finally:
                gate.set()
                o.stop.set()
                o.worker.join(3)
        self.assertFalse(o.worker.is_alive())
        self.assertEqual(o.offer(self.e,{})["drop_reason"],"worker_stopped")
        self.assertEqual(o.written,3)

    def test_worker_isolated_from_execution_and_backpressure(self):
        journal=Mock()
        o=Observer(self.s,journal=journal)
        o.process((self.e,{},time.monotonic()-20,1))
        journal.connect.assert_not_called()
        self.assertEqual(o.delayed,1)
        with self.assertRaises(ValueError):Observer(self.s,0)
        self.assertEqual(o.offer(self.e,{"bars":range(2001)})["drop_reason"],"oversized_frame")

    def test_evidence_lock_and_recovery(self):
        self.s.append({"at":1})
        o=Observer(self.s)
        db=sqlite3.connect(self.s.path)
        try:
            db.execute("begin exclusive")
            o.start()
            o.offer(self.e,{})
            o.queue.join()
            self.assertEqual(o.failed,1)
        finally:db.close()
        o.offer(self.e,{})
        o.stop.set()
        o.worker.join(3)
        self.assertEqual(o.written,1)
        self.assertEqual(self.s.recent()[0]["writer"]["failed"],1)
