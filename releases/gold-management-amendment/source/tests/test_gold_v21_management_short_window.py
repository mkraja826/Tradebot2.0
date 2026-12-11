import unittest
from dataclasses import replace
from recover_trading.gold_v2_engine import Bar
from recover_trading.gold_v2_mark_controller import management_report

class ShortManagementWindowTests(unittest.TestCase):
    def test_safety_matrix(self):
        end=1800000000
        bars=[Bar(end-(749-i)*300,3700+i*.05,3700+i*.05+.7,3700+i*.05-.7,3700+i*.05+.1,1) for i in range(750)]
        def inject(i):
            rows=list(bars)
            rows[i]=replace(rows[i],h=rows[i].h+30)
            return rows
        recent=end-9000
        cases=[
            ('clean',bars,end,recent,'observed',None),
            ('prefer_500',inject(100),end,recent,'observed',500),
            ('allow_201',inject(400),end,recent,'observed',201),
            ('episode_anomaly',inject(740),end,recent,'historical_extreme_range_unverified',None),
            ('old_episode',inject(400),end,bars[400].ts,'historical_extreme_range_unverified',None),
            ('invalid',bars[:400]+[replace(bars[400],l=-1)]+bars[401:],end,recent,'invalid_ohlcv',None),
            ('gap',bars[:400]+bars[401:],end,recent,'future_misaligned_or_gap',None),
            ('stale',bars,end+300,recent,'stale',None),
            ('latest',inject(749),end,recent,'extreme_range_unverified',None),
            ('no_boundary',inject(400),end,None,'historical_extreme_range_unverified',None),
            ('short_history',bars[-200:],end,recent,'insufficient_history',None),
        ]
        for name,rows,at,signal,want,window in cases:
            with self.subTest(case=name):
                r=management_report(rows,at,signal_boundary=signal)
                self.assertEqual((r['data_quality'],r.get('management_window',{}).get('bars')),(want,window))
