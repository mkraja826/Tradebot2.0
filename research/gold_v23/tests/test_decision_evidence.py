import tempfile, unittest, sqlite3
from pathlib import Path
from unittest.mock import patch
from research.gold_v23.decision_evidence import Store,Observer,record

class StoreTests(unittest.TestCase):
    def setUp(self):
        root=tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.store=Store(Path(root.name)/"audit"/"test.db",reserve=0)
        self.event=dict(observed_at=123,status="no_enabled_opportunity",market={"boundary":0},
                        quote={"observed_at":120},account={"secret":"omitted"})

    def test_round_trip(self):
        row=record(self.event,{})
        self.store.append(row)
        self.assertEqual(self.store.recent(),[row])
        self.assertEqual(row["quote_age"],3)
        self.assertNotIn("account",row)

    def test_failed_writer_and_queue_full(self):
        watcher=Observer(self.store,1)
        watcher.offer(self.event,{})
        self.assertEqual(watcher.offer(self.event,{})["dropped"],1)
        with patch.object(self.store,"append",side_effect=OSError("low_space")):
            watcher.process((self.event,{}))
        self.assertEqual((watcher.failed,watcher.last,watcher.error),(1,None,"low_space"))
        watcher.process((self.event,{}))
        self.assertEqual((watcher.written,watcher.last,watcher.error),(1,123,None))

    def test_unknown_schema(self):
        self.store.append(record(self.event,{}))
        db=sqlite3.connect(self.store.path)
        db.execute("pragma user_version=2")
        db.close()
        with self.assertRaises(ValueError):self.store.connect()

    def test_retention(self):
        self.store.append(record(self.event,{}))
        self.store.append(record(dict(self.event,observed_at=99*86400),{}))
        self.assertEqual(len(self.store.recent()),1)
