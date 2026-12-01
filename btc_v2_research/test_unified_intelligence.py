import unittest
from btc_v2_research.unified_intelligence import Registry

class RegistryTests(unittest.TestCase):
    def test_session_isolation(self):
        r=Registry()
        g=r.reset_market()
        row=dict(event_time=100,available_at=101,local_window_observed=True)
        self.assertTrue(r.publish("book",row,101,g))
        self.assertIsNotNone(r.snapshot(102)["observations"]["book"])
        r.reset_market()
        self.assertFalse(r.publish("book",row,102,g))
        self.assertIsNone(r.snapshot(102)["observations"]["book"])

    def test_event_freshness(self):
        r=Registry()
        g=r.reset_market()
        r.publish("book",dict(event_time=100,available_at=111),111,g)
        self.assertIsNone(r.snapshot(111)["observations"]["book"])

    def test_future_rejected(self):
        r=Registry()
        with self.assertRaises(ValueError):
            r.publish("macro",dict(available_at=200),100)

    def test_no_execution_authority(self):
        self.assertFalse(Registry().snapshot(100)["execution_authorized"])
