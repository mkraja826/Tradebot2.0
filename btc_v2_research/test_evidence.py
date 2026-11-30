import unittest
from datetime import datetime, timezone
from btc_v2_research.evidence import decode

class EvidenceTests(unittest.TestCase):
    now = datetime(2026,11,30,tzinfo=timezone.utc)
    def test_frequency(self):
        row=decode("WALCL","observation_date,WALCL\n2026-11-25,7\n",self.now)
        self.assertEqual(row["frequency"],"weekly")
        self.assertFalse(row["publication_time_verified"])
    def test_missing_exchange_metric(self):
        with self.assertRaises(KeyError):
            decode("exchange_flows",'{"data":[{"asset":"btc","time":"2020-01-01T00:00:00Z"}]}',self.now)
    def test_invalid_derivative_not_counted(self):
        with self.assertRaises((ValueError,TypeError)):
            decode("oi",'{"symbol":"BTCUSDT","time":123}',self.now)
