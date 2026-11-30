import unittest
from btc_v2_research.derivatives_history import normalize_oi
from btc_v2_research.flow_alignment import AsOf,reconstruct

def row(t,q):
    return dict(symbol="BTCUSDT",create_time="2026-09-01 "+t,sum_open_interest=str(q))

class HistoricalFlowTests(unittest.TestCase):
    def test_unordered_identical_duplicate(self):
        a=row("00:00:00",100)
        b=row("00:05:00",110)
        r=normalize_oi([b,a,a])
        self.assertEqual(len(r),2)
        self.assertAlmostEqual(r[1]["change_pct"],10)
        self.assertFalse(r[1]["coverage_verified"])
    def test_conflict(self):
        with self.assertRaises(ValueError):
            normalize_oi([row("00:00:00",100),row("00:00:00",101)])
    def test_gap(self):
        self.assertIsNone(normalize_oi([row("00:00:00",100),row("00:10:00",110)])[1]["change_pct"])
    def test_asof(self):
        a=AsOf([dict(available_at=100,event_time=90)])
        self.assertIsNone(a.at(99,30))
        self.assertIsNotNone(a.at(100,30))
        self.assertIsNone(a.at(131,30))
    def test_cvd_gap(self):
        r=reconstruct([dict(bucket_end=t,delta_ratio=.5,notional_usdt=100) for t in (30,60,120)])
        self.assertEqual([x["cvd_usdt"] for x in r],[50,100,50])

    def test_quarantine_invalid_and_gap(self):
        rejected=[]
        r=normalize_oi([row("00:00:00",100),row("00:05:00",0),row("00:10:00",110),row("00:15:00",121)],quarantine=rejected)
        self.assertEqual(len(rejected),1)
        self.assertEqual(len(r),3)
        self.assertIsNone(r[1]["change_pct"])
        self.assertAlmostEqual(r[2]["change_pct"],10)
    def test_quarantine_duplicate_timestamp(self):
        rejected=[]
        r=normalize_oi([row("00:00:00",100),row("00:00:00","nan")],quarantine=rejected)
        self.assertEqual(r,[])
        self.assertEqual(len(rejected),1)
    def test_invalid_default_strict(self):
        with self.assertRaises(ValueError):
            normalize_oi([row("00:00:00",0)])
