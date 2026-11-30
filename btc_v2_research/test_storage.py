import tempfile
import unittest
from btc_v2_research.storage import ResearchStore, RETENTION

def report(recent=True):
    return {"mode":"public_research_only","providers":[{"provider":"bybit","status":"schema_valid","usable_recent":recent}]}

class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.store=ResearchStore(self.temp.name)
    def tearDown(self):
        self.store.close()
        self.temp.cleanup()
    def test_health(self):
        self.store.append(report(),100)
        self.store.append(report(False),101)
        self.assertEqual(self.store.health(102)["bybit"]["observed_recent_fraction"],0.5)
    def test_retention(self):
        self.store.append(report(),1)
        self.store.append(report(),RETENTION+2)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM research_snapshots").fetchone()[0],1)
    def test_reject_other_modes(self):
        with self.assertRaises(ValueError):
            self.store.append({"mode":"execution"})
    def test_record_bound(self):
        with self.assertRaises(ValueError):
            self.store.append({**report(),"extra":"x"*65536})
    def test_empty_window(self):
        self.assertEqual(self.store.health(100),{})
