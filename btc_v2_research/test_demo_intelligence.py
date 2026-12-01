import unittest
import asyncio
import json
import threading
import time
from unittest.mock import patch
from btc_v2_research.demo_intelligence import Intelligence,LiveObservation,TOPICS,stream


class IntelligenceTests(unittest.TestCase):
    def test_reconnect_clears_all_inputs(self):
        state=Intelligence();state.connect(100)
        state.ingest(dict(topic=TOPICS[2],type="snapshot",ts=100000,
            data=dict(symbol="BTCUSDT",openInterest="100",fundingRate="0.0001",fundingIntervalHour="8")),100)
        self.assertIsNotNone(state.observations(100)["funding"])
        state.disconnect()
        self.assertTrue(all(v is None for v in state.observations(101).values()))
    def test_missing_data_is_not_zero_or_complete(self):
        state=Intelligence();state.connect(100)
        self.assertTrue(all(v is None for v in state.observations(100).values()))
        self.assertIsNone(LiveObservation(None).at(100,30))
    def test_funding_interval_and_oi_observed_window(self):
        state=Intelligence();state.connect(100)
        for now,oi in ((100,"100"),(400,"101")):
            state.ingest(dict(topic=TOPICS[2],type="snapshot",ts=now*1000,
                data=dict(symbol="BTCUSDT",openInterest=oi,fundingRate="0.0001",fundingIntervalHour="8")),now)
        result=state.observations(400)
        self.assertAlmostEqual(result["oi"]["change_pct"],1)
        self.assertFalse(result["oi"]["exchange_completeness_verified"])
        state.ticker["fundingIntervalHour"]="4"
        self.assertIsNone(state.observations(400)["funding"])
    def test_liquidated_position_side_maps_to_forced_execution(self):
        state=Intelligence();state.connect(100)
        state.ingest(dict(topic=TOPICS[3],ts=161000,data=[
            dict(s="BTCUSDT",S="Buy",T=161000,v="2",p="60000"),
            dict(s="BTCUSDT",S="Sell",T=161000,v="1",p="60000")]),161)
        row=state.observations(161)["liquidations"]
        self.assertEqual(row["forced_sell_notional"],120000)
        self.assertEqual(row["forced_buy_notional"],60000)
    def test_future_stale_and_wrong_symbol_rejected(self):
        state=Intelligence();state.connect(100)
        for stamp in (101000,80000):
            with self.assertRaises(ValueError):state.ingest(dict(topic=TOPICS[2],ts=stamp),100)
        with self.assertRaises(ValueError):
            state.ingest(dict(topic=TOPICS[2],type="snapshot",ts=100000,
                data=dict(symbol="ETHUSDT",openInterest="100")),100)
    def test_local_trade_window_deduplicates_and_reports_ratio(self):
        state=Intelligence();state.connect(100)
        message=dict(topic=TOPICS[0],ts=161000,data=[dict(s="BTCUSDT",S="Buy",T=161000,p="60000",v="2",i="one")])
        state.ingest(message,161);state.ingest(message,161)
        row=state.observations(161)["flow"]
        self.assertEqual(row["delta_ratio"],1)
        self.assertEqual(len(state.flow.rows),1)
        self.assertIsNone(LiveObservation(row).at(200,30))

    def test_evaluation_uses_decision_time_after_candle_collection(self):
        state=Intelligence();state.connect(100)
        for now,oi in ((100,"100"),(400,"101")):
            state.ingest(dict(topic=TOPICS[2],type="snapshot",ts=now*1000,
                data=dict(symbol="BTCUSDT",openInterest=oi,fundingRate="0.0001",fundingIntervalHour="8")),now)
        state.ingest(dict(topic=TOPICS[0],ts=400000,data=[
            dict(s="BTCUSDT",S="Buy",T=400000,p="60000",v="2",i="one")]),400)
        context=dict(status="observed",asof=400,hour_trend=1,checks=dict(ema9_15m=2,ema21_15m=1))
        with patch("btc_v2_research.demo_intelligence.signal",return_value=context):
            report=state.evaluate(dict(five=[],fifteen=[],hour=[],asof=399),clock=lambda:400)
        self.assertEqual(report["weighted"]["coverage"],65)
        self.assertFalse(report["weighted"]["exchange_completeness_verified"])
        self.assertEqual(report["weighted"]["details"]["flow"]["status"],"available")
        with self.assertRaises(ValueError):state.evaluate(dict(asof=1),clock=lambda:400)

    def test_initial_data_before_subscription_ack_is_buffered(self):
        stop=threading.Event();state=Intelligence();now=time.time()
        data=dict(topic=TOPICS[2],type="snapshot",ts=int(now*1000),
            data=dict(symbol="BTCUSDT",openInterest="100",fundingRate="0.0001",fundingIntervalHour="8"))
        class WS:
            def __init__(self):self.messages=[data,dict(op="subscribe",success=True)]
            async def __aenter__(self):return self
            async def __aexit__(self,*args):return False
            async def send(self,payload):pass
            async def recv(self):
                message=self.messages.pop(0)
                if not self.messages:stop.set()
                return json.dumps(message)
        asyncio.run(stream(state,stop,connect=lambda *args,**kwargs:WS()))
        self.assertIsNotNone(state.observations(time.time())["funding"])

    def test_deep_book_proves_requested_band_before_using_imbalance(self):
        state=Intelligence();state.connect(100)
        message=dict(topic=TOPICS[1],type="snapshot",ts=100000,cts=100000,
            data=dict(s="BTCUSDT",u=1,seq=1,b=[["59999","1"],["59900","1"]],
                      a=[["60001","1"],["60100","1"]]))
        state.ingest(message,100)
        self.assertIsNotNone(state.observations(100)["book"])
        message["data"]["b"]=[["59999","1"]];message["data"]["a"]=[["60001","1"]]
        state.ingest(message,100)
        self.assertIsNone(state.observations(100)["book"])

    def test_diagnostics_distinguish_warmup_quiet_feed_and_unconfigured_macro(self):
        state=Intelligence()
        result=state.diagnostics(100)
        self.assertFalse(result['stream_active'])
        self.assertEqual(result['feature_diagnostics']['flow']['reason'],'stream_disconnected')
        state.connect(100)
        self.assertEqual(state.diagnostics(110)['feature_diagnostics']['liquidations']['reason'],'window_warmup')
        state.ingest(dict(topic=TOPICS[2],type='snapshot',ts=161000,
            data=dict(symbol='BTCUSDT',openInterest='100',fundingRate='0.0001',fundingIntervalHour='8')),161)
        result=state.diagnostics(161)
        self.assertTrue(result['stream_active'])
        self.assertEqual(result['feature_diagnostics']['liquidations']['reason'],'no_recent_events_or_incomplete_window')
        self.assertEqual(result['feature_diagnostics']['macro']['reason'],'provider_not_configured')
        self.assertEqual(result['feature_diagnostics']['oi']['reason'],'five_minute_window_warmup_or_gap')
        self.assertEqual(result['feature_diagnostics']['funding']['status'],'available')
        self.assertIsNone(state.observations(161)['liquidations'])
        self.assertFalse(result['exchange_completeness_verified'])
        self.assertEqual(state.diagnostics(182)['feature_diagnostics']['funding']['reason'],'stream_stale_or_clock_invalid')

    def test_diagnostics_reject_invalid_time_and_reset_on_reconnect(self):
        state=Intelligence();state.connect(100)
        for value in (True,float('nan'),float('inf'),'100'):
            with self.assertRaises(ValueError):state.diagnostics(value)
        state.disconnect()
        self.assertIsNone(state.diagnostics(200)['stream_session_age'])
        self.assertEqual(state.diagnostics(200)['feature_diagnostics']['book']['reason'],'stream_disconnected')


if __name__=="__main__":unittest.main()
