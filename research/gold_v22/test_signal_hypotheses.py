import unittest
from dataclasses import replace
from signal_hypotheses import (Bar, volatility_expansion, vwap_mean_reversion,
                               opening_range_breakout)

SOURCE = "externally_verified_xaut_trade_volume_candles"


def bars(prices, width=1, volume=10):
    return [Bar((i+1)*300, p, p+width, p-width, p, volume)
            for i,p in enumerate(prices)]


class SignalTests(unittest.TestCase):
    def assert_candidate(self, r, direction):
        self.assertEqual(r["status"], "candidate")
        self.assertEqual(r["direction"], direction)
        self.assertFalse(r["execution_eligible"])
        self.assertEqual(r["execution_effect"], "none")

    def test_volatility_long_and_short(self):
        for direction, price in (("LONG",105), ("SHORT",95)):
            with self.subTest(direction=direction):
                b = bars([100]*26)
                b[20:25] = [replace(x,h=100.2,l=99.8) for x in b[20:25]]
                b[-1] = Bar(7800,100,max(100,price)+1,min(100,price)-1,price)
                self.assert_candidate(volatility_expansion(b,7800),direction)

    def test_volatility_no_compression(self):
        self.assertEqual(volatility_expansion(bars([100]*26),7800)["status"],"no_signal")

    def test_volatility_rejects_future_stale_and_gap(self):
        b = bars([100]*26)
        for rows, now in ((b,7799),(b,8100),(b[:10]+b[11:],7800)):
            with self.subTest(now=now):
                self.assertEqual(volatility_expansion(rows,now)["status"],"input_unverified")

    def test_vwap_rejects_mark_volume(self):
        b = bars([100]*21)
        self.assertEqual(vwap_mean_reversion(b,6300,source="mark",
            session_start=0,session_end=9000)["status"],"volume_source_unverified")

    def test_vwap_rejects_zero_volume(self):
        b = bars([100]*21,volume=0)
        self.assertEqual(vwap_mean_reversion(b,6300,source=SOURCE,
            session_start=0,session_end=9000)["status"],"volume_or_session_incomplete")

    def test_vwap_long_and_short(self):
        for sign,direction in ((1,"LONG"),(-1,"SHORT")):
            p = [100+sign*(i%2-.5) for i in range(19)]
            p += [100-sign*10,100-sign*2]
            b = bars(p)
            self.assert_candidate(vwap_mean_reversion(b,6300,source=SOURCE,
                session_start=0,session_end=9000),direction)

    def test_vwap_rejects_missing_session_start(self):
        b = bars([100]*22)[1:]
        self.assertEqual(vwap_mean_reversion(b,6600,source=SOURCE,
            session_start=0,session_end=9000)["status"],"volume_or_session_incomplete")

    def test_orb_long_and_short(self):
        for direction,price in (("LONG",103),("SHORT",97)):
            b = bars([100]*6+[price])
            self.assert_candidate(opening_range_breakout(b,2100,
                session_start=0,session_end=9000),direction)

    def test_orb_does_not_repeat_crossing(self):
        b = bars([100]*6+[103,104])
        self.assertEqual(opening_range_breakout(b,2400,session_start=0,
            session_end=9000)["status"],"no_signal")

    def test_orb_rejects_incomplete_opening(self):
        b = bars([100]*6+[103])[1:]
        self.assertEqual(opening_range_breakout(b,2100,session_start=0,
            session_end=9000)["status"],"opening_range_incomplete")

    def test_orb_rejects_before_range_end(self):
        self.assertEqual(opening_range_breakout(bars([100]*6),1800,
            session_start=0,session_end=9000)["status"],"outside_entry_window")

    def test_orb_rejects_invalid_session(self):
        self.assertEqual(opening_range_breakout(bars([100]*7),2100,
            session_start=1,session_end=9000)["status"],"input_unverified")


if __name__ == "__main__":
    unittest.main()
