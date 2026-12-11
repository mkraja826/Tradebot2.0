import unittest
from recover_trading.gold_v2_engine import Bar
from recover_trading.gold_v2_mark_aggregation import aggregate
from recover_trading.gold_v2_mark_model import corroborate_hourly
NOW=3600000
class HourlyTest(unittest.TestCase):
    def fixture(self):
        fine=[Bar(t,100,101,99,100,0) for t in range(NOW-250*3600+300,NOW+1,300)]
        f=fine[100*12]; fine[100*12]=Bar(f.ts,100,130,99,100,0)
        peer=[Bar(b.ts,b.o/1.013,b.h/1.013,b.l/1.013,b.c/1.013,0) for b in fine]
        a,b=aggregate(fine,3600),aggregate(peer,3600)
        return a,b,{a[100].ts:(fine[1200:1212],peer[1200:1212])}
    def test_verified(self):
        a,b,e=self.fixture()
        self.assertEqual(corroborate_hourly(a,b,e,NOW)["status"],"historical_volatility_corroborated")
    def test_missing(self):
        a,b,e=self.fixture()
        self.assertEqual(corroborate_hourly(a,b,{},NOW)["status"],"historical_extreme_range_unverified")
    def test_mismatch(self):
        a,b,e=self.fixture(); t=a[100].ts; e[t]=(e[t][0][1:],e[t][1])
        self.assertEqual(corroborate_hourly(a,b,e,NOW)["status"],"historical_extreme_range_unverified")
    def test_current_shock(self):
        a,b,e=self.fixture();a[-1]=Bar(NOW,100,150,99,100,0)
        self.assertEqual(corroborate_hourly(a,b,e,NOW)["status"],"current_true_range_unverified")
    def test_gap(self):
        a,b,e=self.fixture();del a[50]
        self.assertEqual(corroborate_hourly(a,b,e,NOW)["status"],"future_misaligned_or_gap")
