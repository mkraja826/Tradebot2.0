import unittest
from dataclasses import replace
from research.gold_v23.candle_observer import observe
from research.gold_v23.historical_backtest import Bar

class ObserverTests(unittest.TestCase):
    def test_extreme_preserved(self):
        bars=[Bar(i*300,5,6,5,6,1) for i in range(1,18)]
        bars[-1]=replace(bars[-1],high=205,volume=80)
        before=tuple(bars)
        out=observe(bars,{})
        self.assertEqual(tuple(bars),before)
        self.assertTrue({"range_over_100","atr_expansion","volume_expansion","long_wick"}<=set(out["flags"]))
        self.assertFalse(out["tape_certified"])
    def test_flat(self):
        bars=[Bar(i*300,5,5,5,5,0) for i in range(1,18)]
        self.assertIn("repeated_ohlcv",observe(bars,{})["flags"])
        self.assertEqual(observe([],{} )["status"],"insufficient_history")
