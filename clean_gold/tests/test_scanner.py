"""Scanner integration tests using synthetic market and account data."""
import unittest
from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
from decimal import Decimal
from clean_gold.scanner import Scanner
from clean_gold.runtime_config import RuntimeConfig
from clean_gold.indicators import Candle

class ScannerTests(unittest.TestCase):
    def setUp(self):
        self.end=datetime(2026,12,21,14,31,tzinfo=timezone.utc)
        self.start=self.end-timedelta(minutes=1)
        self.config=RuntimeConfig("123",456)
        self.frames={}
        for frame,minutes in (("15m",15),("1h",60),("4h",240)):
            self.frames[frame]=[Candle(self.start-timedelta(minutes=minutes*(60-i)),1901+i,1899+i,1900+i) for i in range(60)]
        self.s=SimpleNamespace(flat=True,equity=Decimal("1000"),available_margin=Decimal("900"),
            mark=Decimal("2000"),contract_size=Decimal(".01"),lot_step=Decimal("1"),
            min_lots=Decimal("1"),tick_size=Decimal(".1"),product_id=456)
        self.market=SimpleNamespace(frames=lambda cutoff:self.frames)
        self.reader=SimpleNamespace(snapshot=lambda **kw:self.s)
        self.ledger=SimpleNamespace(get=lambda cid:None)
        self.scanner=Scanner(self.config,self.market,self.reader,self.ledger)
    def scan(self):return self.scanner.scan(self.start,self.end)
    def test_long(self):
        p=self.scan()
        self.assertEqual(p["status"],"planned")
        self.assertEqual(p["side"],"buy")
    def test_daily_order(self):
        self.ledger.get=lambda cid:{"state":"closed"}
        self.assertEqual(self.scan()["status"],"daily_order_exists")
    def test_open_position(self):
        self.s.flat=False
        self.assertEqual(self.scan()["status"],"ineligible")
    def test_missing_history(self):
        self.frames["4h"]=[]
        self.assertEqual(self.scan()["status"],"insufficient_history")
    def test_bad_duration(self):
        with self.assertRaises(ValueError):self.scanner.scan(self.start,self.end+timedelta(minutes=1))
