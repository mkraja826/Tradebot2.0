from unittest import TestCase
from dataclasses import replace
from research.gold_v23.continuity_evidence import Coverage,inspect_prints
from research.gold_v23.historical_backtest import Bar
from research.gold_v23.vwap_mean_reversion import TradePrint

class CoverageTests(TestCase):
    def bars(self,start):
        return [Bar(t,1,1,1,1,1,(TradePrint(t,1,1),)) for t in range(start,start+1500,300)]
    def test_weekend(self):
        bs=self.bars(1797724800)
        x=Coverage().observe(bs,bs[-1].end,expected=5)
        self.assertEqual(x["opening_range"],"outside_window")
        self.assertTrue(x["vwap_eligible"])
    def test_monday_and_recovery(self):
        bs=self.bars(1797811200)
        watcher=Coverage()
        x=watcher.observe([replace(bs[0],prints=None)]+bs[1:],bs[-1].end,expected=5)
        self.assertEqual(x["opening_range"],"in_session_missing")
        y=watcher.observe(bs,bs[-1].end+10,expected=5)
        self.assertEqual(len(y["recovered"]),1)
        self.assertEqual(y["opening_range"],"in_session_missing") # zero-width range
    def test_mismatch_and_duplicate(self):
        r=inspect_prints(self.bars(1797811200)[0],[(1,"2","1")]*2)
        self.assertFalse(r["ohlc_matches"])
        self.assertFalse(r["volume_matches"])
        self.assertEqual(r["identical_prints"],1)
    def test_earlier_gap_independent(self):
        bs=self.bars(1797811200)
        y=Coverage().observe([replace(bs[0],start=bs[0].start-300,prints=None)]+bs,bs[-1].end,expected=6)
        self.assertFalse(y["rolling_complete"])
        self.assertTrue(y["vwap_eligible"])
