import unittest
from btc_v2_research.depth_history import normalize_depth

def row(p,n):
    return dict(timestamp="2026-09-01 00:00:04",percentage=str(p),depth=str(n),notional=str(n))

class DepthTests(unittest.TestCase):
    def test_pair(self):
        r=normalize_depth([row(1,25),row(-1,75)])[0]
        self.assertAlmostEqual(r["imbalance"],.5)
        self.assertTrue(r["paired"])
        self.assertFalse(r["coverage_verified"])
        self.assertEqual(r["available_at"]-r["event_time"],2)
    def test_missing(self):
        self.assertIsNone(normalize_depth([row(-1,75)])[0]["imbalance"])
    def test_zero(self):
        self.assertIsNone(normalize_depth([row(-1,0),row(1,0)])[0]["imbalance"])
    def test_conflict(self):
        with self.assertRaises(ValueError):
            normalize_depth([row(-1,75),row(-1,76)])
    def test_invalid(self):
        with self.assertRaises(ValueError):
            normalize_depth([row(1,-1)])
