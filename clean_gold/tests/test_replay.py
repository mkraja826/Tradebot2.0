"""Synthetic replay and execution accounting regression."""
import unittest
from datetime import datetime,timedelta,timezone
from clean_gold.backtest import Bar,exit_on_bar,net_pnl
from clean_gold.replay import replay
from clean_gold.indicators import Candle

class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.t=datetime(2026,12,21,15,0,tzinfo=timezone.utc)
    def bar(self,o,h,l,c,i=0):
        t=self.t+timedelta(minutes=i)
        return Bar(t,t+timedelta(minutes=1),o,h,l,c)
    def test_long_both_levels(self):
        self.assertEqual(exit_on_bar("long",94,118,self.bar(100,120,90,105)),("stop",94))
    def test_short_both_levels(self):
        self.assertEqual(exit_on_bar("short",106,82,self.bar(100,110,80,95)),("stop",106))
    def test_gap_stop(self):
        self.assertEqual(exit_on_bar("long",94,118,self.bar(90,95,89,92)),("stop",90))
    def test_target(self):
        self.assertEqual(exit_on_bar("short",106,82,self.bar(100,101,80,85)),("target",82))
    def test_costs(self):
        p=net_pnl("long",100,118,2,1,.001)
        self.assertAlmostEqual(p["gross"],36)
        self.assertAlmostEqual(p["fees"],.436)
        self.assertAlmostEqual(p["net"],35.564)
    def test_short_loss(self):
        self.assertAlmostEqual(net_pnl("short",100,106,2,1,.001)["net"],-12.412)
    def test_replay_next_open(self):
        frames={}
        for f,m in (("15m",15),("1h",60),("4h",240)):
            frames[f]=[Candle(self.t-timedelta(minutes=m*(59-i)),2002+i,1998+i,2000+i) for i in range(60)]
        bars=[self.bar(2060,2061,2059,2060),self.bar(2062,2082,2061,2080,1)]
        r=replay(bars,frames,initial_equity=10000,contract_size=1,lot_step=1,min_lots=1)
        self.assertEqual(r["closed_trades"],1)
        self.assertEqual(r["trades"][0]["entry"],2062)
        self.assertEqual(r["trades"][0]["reason"],"target")
        self.assertEqual(r["win_rate"],1)
        self.assertAlmostEqual(r["closed_equity"],10000+r["trades"][0]["net"])
        self.assertEqual(r["max_closed_equity_drawdown"],0)
    def test_empty_replay(self):
        r=replay([],{},initial_equity=10000,contract_size=1,lot_step=1,min_lots=1)
        self.assertEqual(r["closed_equity"],10000)
        self.assertIsNone(r["win_rate"])
