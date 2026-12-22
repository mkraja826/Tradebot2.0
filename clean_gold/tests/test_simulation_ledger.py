"""Persistent simulated execution regression."""
import unittest,sqlite3
from decimal import Decimal
from datetime import date
from tempfile import TemporaryDirectory
from pathlib import Path
from clean_gold.intent import build_intent
from clean_gold.simulation_ledger import SimulationLedger

class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"sim.sqlite"
        self.ledger=SimulationLedger(self.path)
    def intent(self,day=21,side="long"):
        return build_intent(ny_date=date(2026,12,day),product_id=123,side=side,
            reference_price=2000,atr=4,tick_size=".1",equity=10000,
            available_margin=10000,contract_size=1,lot_step=1,min_lots=1)
    def test_restart(self):
        r=self.ledger.open(self.intent(),2001)
        self.assertEqual(SimulationLedger(self.path).active(),r)
    def test_duplicate(self):
        a=self.ledger.open(self.intent(),2001)
        b=self.ledger.open(self.intent(),2010)
        self.assertEqual(a,b)
    def test_fixed_bracket(self):
        a=self.ledger.open(self.intent(),2001)
        self.assertEqual(self.ledger.observe(2005),a)
        self.assertEqual(Decimal(a["stop"]),Decimal("1995"))
        self.assertEqual(Decimal(a["target"]),Decimal("2019"))
    def test_target(self):
        self.ledger.open(self.intent(),2001)
        r=self.ledger.observe(2020)
        self.assertEqual((r["status"],r["reason"],Decimal(r["exit_price"])),("closed","target",Decimal("2019")))
        self.assertIsNone(self.ledger.active())
    def test_gap_stop(self):
        self.ledger.open(self.intent(),2001)
        r=self.ledger.observe(1990)
        self.assertEqual((r["reason"],r["exit_price"]),("stop","1990"))
    def test_single_position(self):
        self.ledger.open(self.intent(),2001)
        with self.assertRaises(sqlite3.IntegrityError):self.ledger.open(self.intent(22),2001)
    def test_closed_day_not_reopened(self):
        self.ledger.open(self.intent(),2001)
        self.ledger.observe(2020)
        self.assertEqual(self.ledger.open(self.intent(),2002)["status"],"closed")
        self.assertIsNone(self.ledger.active())
    def test_short_next_day(self):
        self.ledger.open(self.intent(),2001)
        self.ledger.observe(2020)
        r=self.ledger.open(self.intent(22,"short"),2001)
        self.assertEqual((Decimal(r["stop"]),Decimal(r["target"])),(Decimal("2007"),Decimal("1983")))
        self.assertEqual(self.ledger.observe(1980)["reason"],"target")
