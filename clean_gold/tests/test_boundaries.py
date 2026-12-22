"""Offline state, session and bracket regression."""
import unittest
from datetime import datetime, date, timezone
from tempfile import TemporaryDirectory
from pathlib import Path
from clean_gold.state import State
from clean_gold.strategy import eligible, bracket, direction

class BoundaryTests(unittest.TestCase):
    def test_winter_open(self):
        self.assertTrue(eligible(datetime(2026,12,21,14,30,tzinfo=timezone.utc),None,True))
    def test_summer_open(self):
        self.assertTrue(eligible(datetime(2026,7,6,13,30,tzinfo=timezone.utc),None,True))
    def test_before_open(self):
        self.assertFalse(eligible(datetime(2026,12,21,14,29,tzinfo=timezone.utc),None,True))
    def test_end_exclusive(self):
        self.assertFalse(eligible(datetime(2026,12,21,17,30,tzinfo=timezone.utc),None,True))
    def test_weekend(self):
        self.assertFalse(eligible(datetime(2026,12,20,15,0,tzinfo=timezone.utc),None,True))
    def test_two_votes(self):
        self.assertEqual(direction(((2,1),(3,2),(1,2))),"long")
        self.assertEqual(direction(((1,2),(2,3),(2,1))),"short")
        self.assertIsNone(direction(((1,2),(2,1),(1,1))))
    def test_brackets(self):
        self.assertEqual(bracket("long",2000,4),(1994,2018))
        self.assertEqual(bracket("short",2000,4),(2006,1982))
    def test_state_restart(self):
        with TemporaryDirectory() as d:
            path=Path(d)/"state.sqlite"
            a=State(path)
            day=date(2026,12,21)
            self.assertTrue(a.reserve_day(day,"one","long"))
            a.set_setting("risk",0.01)
            b=State(path)
            self.assertFalse(b.reserve_day(day,"two","short"))
            self.assertEqual(b.day_record(day)["intent_id"],"one")
            self.assertEqual(b.get_setting("risk"),0.01)
            self.assertTrue(b.reserve_day(date(2026,12,22),"three","short"))
