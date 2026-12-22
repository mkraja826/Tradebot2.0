"""Offline regression tests; no network or credentials."""
import unittest
from datetime import datetime, timedelta, timezone
from clean_gold.indicators import Candle
from clean_gold.engine import preview

class EngineTests(unittest.TestCase):
    def setUp(self):
        self.open = datetime(2026,12,21,15,0,tzinfo=timezone.utc)
        self.close = self.open + timedelta(minutes=1)
    def args(self, trend=1):
        frames={}
        for frame, minutes in (("15m",15),("1h",60),("4h",240)):
            frames[frame]=[Candle(self.open-timedelta(minutes=minutes*(59-i)),
                2000+trend*i+2,2000+trend*i-2,2000+trend*i) for i in range(60)]
        return dict(frames=frames,bar_open=self.open,bar_close=self.close,
                    last_trade_date=None,flat=True,equity=10000,available_margin=10000,
                    reference_price=2000,contract_size=1,lot_step=1,min_lots=1)
    def test_long(self):
        p=preview(**self.args())
        self.assertEqual(p["side"],"long")
        self.assertEqual(p["status"],"preview")
        self.assertAlmostEqual(p["indicative_target"]-2000,3*(2000-p["indicative_stop"]))
        self.assertLessEqual(p["sizing"]["estimated_stop_cost"],p["sizing"]["risk_budget"])
    def test_short(self):
        p=preview(**self.args(-1))
        self.assertEqual(p["side"],"short")
        self.assertAlmostEqual(2000-p["indicative_target"],3*(p["indicative_stop"]-2000))
    def test_open_position(self):
        a=self.args();a["flat"]=False
        self.assertEqual(preview(**a)["status"],"ineligible")
    def test_daily_limit(self):
        a=self.args();a["last_trade_date"]=self.open.date()
        self.assertEqual(preview(**a)["status"],"ineligible")
    def test_outside_window(self):
        a=self.args();a["bar_open"]+=timedelta(hours=4);a["bar_close"]+=timedelta(hours=4)
        self.assertEqual(preview(**a)["status"],"ineligible")
    def test_missing_history(self):
        a=self.args();a["frames"]["4h"]=[]
        self.assertEqual(preview(**a)["status"],"insufficient_history")
    def test_no_margin(self):
        a=self.args();a["available_margin"]=0
        self.assertEqual(preview(**a)["status"],"insufficient_size")
    def test_future_candle_ignored(self):
        a=self.args();expected=preview(**a)
        a["frames"]["15m"].append(Candle(self.open+timedelta(minutes=15),10002,9998,10000))
        self.assertEqual(preview(**a),expected)

if __name__=="__main__":
    unittest.main()
