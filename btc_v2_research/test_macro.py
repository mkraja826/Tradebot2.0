import unittest
from datetime import date
from btc_v2_research.macro import parse,collect

class MacroTests(unittest.TestCase):
    def test_missing_and_future(self):
        row=parse("observation_date,DGS10\n2026-01-01,4.1\n2026-01-02,.\n2026-01-03,4.2\n2026-01-05,5\n","DGS10",date(2026,1,4))
        self.assertEqual(row["value"],4.2)
        self.assertEqual(row["previous_value"],4.1)
        self.assertEqual(row["calendar_age_days"],1)
        self.assertFalse(row["publication_time_verified"])
    def test_empty(self):
        with self.assertRaises(ValueError):
            parse("observation_date,DGS10\n2026-01-01,NaN\n","DGS10",date(2026,1,4))
    def test_isolation(self):
        def fetch(series):
            if series=="DGS10":
                raise OSError()
            return "observation_date,"+series+"\n2026-01-01,4\n"
        result=collect(fetch,date(2026,1,4))
        self.assertEqual(result["treasury_10y"]["status"],"failed")
        self.assertEqual(result["sp500"]["status"],"observed")
