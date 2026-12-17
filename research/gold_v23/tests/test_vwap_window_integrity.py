"""Causal VWAP window acceptance using actual trade-print fixtures."""
import unittest
from dataclasses import replace
from research.gold_v23.backtest_features import vwap_at
from research.gold_v23.historical_backtest import Bar
from research.gold_v23.vwap_mean_reversion import TradePrint

class VwapWindowTests(unittest.TestCase):
    def bar(self,t,p=100,q=1):
        return Bar(t,p,p,p,p,q,prints=(TradePrint(t+1,p,q),))
    def test_empty_history_is_unknown(self):
        self.assertIsNone(vwap_at((),300,600))
    def test_duplicate_cannot_mask_missing_interval(self):
        a,b,c=self.bar(300),self.bar(600),self.bar(1200)
        self.assertIsNone(vwap_at((a,b,b,c),300,1500))
    def test_non_aligned_window_rejected(self):
        self.assertIsNone(vwap_at((self.bar(300),),300,601))
    def test_invalid_print_outside_its_bar_rejected(self):
        a=replace(self.bar(300),prints=(TradePrint(650,100,1),))
        self.assertIsNone(vwap_at((a,self.bar(600)),300,900))
    def test_unordered_bars_rejected(self):
        self.assertIsNone(vwap_at((self.bar(600),self.bar(300)),300,900))
    def test_later_missing_tape_does_not_change_prior_vwap(self):
        a,b=self.bar(300,100,1),self.bar(600,104,3)
        c=replace(self.bar(900),prints=None)
        v=vwap_at((a,b,c),300,900)
        self.assertAlmostEqual(v.value,103)
        self.assertAlmostEqual(v.sigma,3**.5)
        self.assertAlmostEqual(v.volume,4)
        self.assertIsNone(vwap_at((a,b,c),300,1200))
    def test_empty_certified_bar_is_not_fabricated_volume(self):
        a=replace(self.bar(300),volume=0,prints=())
        v=vwap_at((a,self.bar(600,104,3)),300,900)
        self.assertEqual(v.value,104)
        self.assertEqual(v.volume,3)
        self.assertIsNone(vwap_at((a,),300,600))
