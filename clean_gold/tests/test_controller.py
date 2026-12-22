"""Offline controller lifecycle integration tests."""
import unittest
from datetime import datetime,timedelta,timezone
from tempfile import TemporaryDirectory
from pathlib import Path
from decimal import Decimal
from clean_gold.controller import Controller
from clean_gold.simulation_ledger import SimulationLedger
from clean_gold.backtest import Bar
from clean_gold.indicators import Candle

class ControllerTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"sim.sqlite"
        self.ledger=SimulationLedger(self.path)
        self.controller=Controller(self.ledger)
        self.start=datetime(2026,12,21,15,0,tzinfo=timezone.utc)
    def cycle(self,minute=0,trend=1,controller=None):
        t=self.start+timedelta(minutes=minute)
        frames={f:[Candle(self.start-timedelta(minutes=m*(59-i)),2000+trend*i+2,
                 2000+trend*i-2,2000+trend*i) for i in range(60)]
                for f,m in (("15m",15),("1h",60),("4h",240))}
        return (controller or self.controller).on_bar(
            bar=Bar(t,t+timedelta(minutes=1),2000,2002,1998,2000),frames=frames,
            equity=10000,available_margin=10000,product_id=123,
            contract_size=1,lot_step=1,min_lots=1,tick_size=".1")
    def test_signal_persisted(self):
        self.assertEqual(self.cycle()["status"],"planned")
        self.assertIsNotNone(SimulationLedger(self.path).pending())
        self.assertIsNone(self.ledger.active())
    def test_restart_next_bar(self):
        self.cycle()
        c=Controller(SimulationLedger(self.path))
        self.assertEqual(self.cycle(1,controller=c)["status"],"position_open")
        self.assertIsNone(self.ledger.pending())
    def test_duplicate_bar(self):
        self.cycle()
        self.assertEqual(self.cycle()["status"],"pending")
        self.assertIsNone(self.ledger.active())
    def test_target_and_daily_limit(self):
        self.cycle();r=self.cycle(1)["position"]
        self.assertEqual(self.controller.on_price(Decimal(r["target"]))["reason"],"target")
        self.assertEqual(self.cycle(2)["status"],"daily_limit")
    def test_short_stop(self):
        self.cycle(trend=-1);r=self.cycle(1,trend=-1)["position"]
        self.assertEqual(r["side"],"sell")
        self.assertEqual(self.controller.on_price(Decimal(r["stop"]))["reason"],"stop")
    def test_missed_bar(self):
        self.cycle()
        self.assertEqual(self.cycle(2)["status"],"planned")
        self.assertIsNone(self.ledger.active())
        self.assertEqual(self.ledger.pending()[0],self.start+timedelta(minutes=3))
    def test_outside_window(self):
        self.assertEqual(self.cycle(240)["status"],"ineligible")
        self.assertIsNone(self.ledger.pending())
    def test_open_position_blocks_signal(self):
        self.cycle();self.cycle(1)
        self.assertEqual(self.cycle(2,trend=-1)["status"],"position_open")
        self.assertIsNone(self.ledger.pending())
