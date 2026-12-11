import unittest
from datetime import datetime

from recover_trading.gold_v2_entry_hours import NEW_YORK, entry_pause_reason


class ContinuousGoldHoursTests(unittest.TestCase):
    def reason(self, date):
        return entry_pause_reason(datetime.fromisoformat(date).replace(tzinfo=NEW_YORK).timestamp())

    def test_all_hours_and_weekends_are_open(self):
        for day in ("2026-12-04", "2026-12-05", "2026-12-06"):
            for hour in range(24):
                with self.subTest(day=day, hour=hour):
                    self.assertIsNone(self.reason(f"{day}T{hour:02}:00:00"))

    def test_full_holiday_uses_new_york_midnight_boundaries(self):
        self.assertIsNone(self.reason("2026-12-24T23:59:59"))
        self.assertEqual(self.reason("2026-12-25T00:00:00"), "nyse_holiday")
        self.assertEqual(self.reason("2026-12-25T23:59:59"), "nyse_holiday")
        self.assertIsNone(self.reason("2026-12-26T00:00:00"))

    def test_early_close_does_not_stop_continuous_entries(self):
        self.assertIsNone(self.reason("2026-12-24T20:00:00"))

    def test_dst_and_calendar_validity(self):
        self.assertIsNone(self.reason("2027-03-14T03:30:00"))
        self.assertEqual(self.reason("2027-12-24T12:00:00"), "nyse_holiday")
        self.assertEqual(self.reason("2029-01-02T12:00:00"), "calendar_update_required")
