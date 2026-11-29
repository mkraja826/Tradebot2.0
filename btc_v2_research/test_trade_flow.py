import unittest
from btc_v2_research.trade_flow import TradeFlow

def msg(i,side="Buy",size="2"):
    return {"topic":"publicTrade.BTCUSDT","data":[{"i":i,"s":"BTCUSDT","S":side,"T":1000000,"p":"100000","v":size}]}

class TradeFlowTests(unittest.TestCase):
    def test_delta(self):
        f=TradeFlow()
        f.ingest(msg("a"),1001)
        f.ingest(msg("b","Sell","1"),1001)
        self.assertEqual(f.summary(1001)["windows"]["60"]["volume_delta_btc"],1)
    def test_duplicate(self):
        f=TradeFlow()
        f.ingest(msg("a"),1001)
        f.ingest(msg("a"),1001)
        self.assertEqual(f.summary(1001)["windows"]["60"]["trade_count"],1)
    def test_capacity(self):
        f=TradeFlow(1)
        f.ingest(msg("a"),1001)
        f.ingest(msg("b"),1001)
        self.assertEqual(f.summary(1001)["capacity_evictions"],1)
    def test_expired(self):
        f=TradeFlow()
        f.ingest(msg("a"),1001)
        self.assertEqual(f.summary(2000)["windows"]["900"]["trade_count"],0)
