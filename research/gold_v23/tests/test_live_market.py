"""Live read adapter acceptance with an allowlisted offline Delta client."""
import unittest
from dataclasses import asdict,replace
from unittest.mock import patch
from research.gold_v23.live_market import LiveMarket
from research.gold_v23 import operational_preview as op
import test_operational_binding as binding
from test_historical_backtest import bar
from test_integration import Adapter

class MarketTests(unittest.TestCase):
    archive=binding.BindingTests.archive
    collector_flat=binding.BindingTests.collector_flat
    def setUp(self):
        binding.BindingTests.setUp(self)
        self.rows=[dict(time=t,open=100,high=101,low=99,close=100,volume=5)
            for t in range(216000-64*300,216000,300)]
        self.calls=[]
        def get(method,path,**kw):
            self.calls.append((method,path,kw))
            if method!="GET":raise AssertionError("mutation")
            if path=="/v2/history/candles":return self.rows
            if path.endswith("/orders/leverage"):
                self.assertTrue(kw["auth"]);return {"leverage":"20"}
            raise AssertionError("unallowlisted read")
        self.b._request=get
        self.feed=LiveMarket(self.b,self.scope,clock=lambda:self.b.now)
    def test_reverse_order_and_unfinished_candle(self):
        self.rows.reverse();self.rows.append(dict(time=216000))
        f=self.feed.completed(count=64)
        self.assertEqual(len(f.bars),64)
        self.assertEqual(f.bars[-1].end,216000)
        self.assertFalse(f.trade_tape_complete)
        self.assertTrue(all(b.prints is None for b in f.bars))
    def test_extreme_structurally_valid_volatility_accepted(self):
        self.rows[-1].update(high=100000,low=.01)
        self.assertEqual(len(self.feed.completed(count=64).bars),64)
    def test_delta_start_boundary_padding_and_current_exclusion(self):
        original=[dict(x) for x in self.rows]
        def delta(method,path,**kw):
            self.assertEqual(method,"GET")
            p=kw["params"]
            self.assertEqual(p["start"],original[0]["time"]-300)
            self.assertEqual(p["end"],216000-1)
            return [r for r in original if p["start"]<r["time"]<=p["end"]]
        self.b._request=delta
        f=self.feed.completed(count=64)
        self.assertEqual(len(f.bars),64)
        self.assertEqual(f.bars[0].start,original[0]["time"])
        self.assertEqual(f.bars[-1].end,216000)
    def test_historical_gaps_do_not_discard_valid_observations(self):
        original=[dict(x) for x in self.rows]
        for rows in (original[1:],original[:20]+original[21:],
                     original[:20]+[dict(original[20],close="NaN")]+original[21:]):
            self.rows=rows
            f=self.feed.completed(count=64)
            self.assertEqual(len(f.bars),63)
            self.assertEqual(f.bars[-1].end,216000)
            self.assertIn("live_candle_history_gap",{w["code"] for w in f.warnings})
            self.assertNotIn("live_candles_retry_required",{w["code"] for w in f.warnings})
    def test_identical_duplicates_ignored_conflicts_excluded(self):
        original=[dict(x) for x in self.rows]
        self.rows=original+[dict(original[20])]
        f=self.feed.completed(count=64)
        self.assertEqual(len(f.bars),64)
        self.assertIn("live_candle_identical_duplicates_ignored",{w["code"] for w in f.warnings})
        self.rows=original+[dict(original[20],close=100.5)]
        f=self.feed.completed(count=64)
        self.assertEqual(len(f.bars),63)
        self.assertNotIn(original[20]["time"],{b.start for b in f.bars})
        self.assertIn("live_candle_conflicting_rows_ignored",{w["code"] for w in f.warnings})
    def test_latest_missing_or_invalid_retries_without_fabrication(self):
        original=[dict(x) for x in self.rows]
        for rows in (original[:-1],original[:-1]+[dict(original[-1],close="NaN")],
                     original[:-1]+[dict(original[-1],low=102)],original[:-1]+[dict(original[-1],time=215701)]):
            self.rows=rows
            f=self.feed.completed(count=64)
            self.assertFalse(f.bars)
            codes={w["code"] for w in f.warnings}
            self.assertIn("live_candle_latest_completed_missing",codes)
            self.assertIn("live_candles_retry_required",codes)
        self.rows=original
        self.assertEqual(len(self.feed.completed(count=64).bars),64)
    def test_transient_candle_read_recovered(self):
        original=self.b._request
        attempts=[]
        def flaky(method,path,**kw):
            attempts.append(path)
            if len(attempts)==1:raise TimeoutError()
            return original(method,path,**kw)
        self.b._request=flaky
        f=self.feed.completed(count=64)
        self.assertEqual(len(f.bars),64)
        self.assertEqual(len(attempts),2)
        self.assertIn("live_candle_retry_recovered",{w["code"] for w in f.warnings})
        self.assertNotIn("live_candles_retry_required",{w["code"] for w in f.warnings})
    def test_retry_never_fabricates_latest_candle(self):
        self.rows.pop()
        f=self.feed.completed(count=64)
        self.assertFalse(f.bars)
        self.assertEqual(len(self.calls),2)
        self.assertIn("live_candle_retry_exhausted",{w["code"] for w in f.warnings})
    def test_missing_latest_recovers_from_new_response_only(self):
        original=self.b._request
        attempts=[]
        def changing(method,path,**kw):
            attempts.append(path)
            rows=original(method,path,**kw)
            return rows[:-1] if len(attempts)==1 else rows
        self.b._request=changing
        f=self.feed.completed(count=64)
        self.assertEqual(len(f.bars),64)
        self.assertEqual(len(attempts),2)
    def test_retry_not_started_after_boundary_changes(self):
        self.rows.pop()
        times=iter((216299,216299,216299,216300))
        self.feed.clock=lambda:next(times)
        f=self.feed.completed(count=64)
        self.assertFalse(f.bars)
        self.assertEqual(len(self.calls),1)
    def test_higher_timeframe_group_never_fabricates_missing_slots(self):
        from research.gold_v23.backtest_features import grouped
        full=self.feed.completed(count=64).bars
        missing=full[10].start
        actual=tuple(b for b in full if b.start!=missing)
        for step in (900,3600):
            expected={b.start:b for b in grouped(full,step) if not b.start<=missing<b.start+step}
            observed={b.start:b for b in grouped(actual,step)}
            self.assertEqual(observed,expected)
    def test_leverage_authenticated_read_and_scope(self):
        self.assertEqual(self.feed.leverage(),20)
        self.assertEqual(self.calls[-1][0],"GET")
        self.feed.scope=replace(self.scope,symbol="BTCUSD")
        with self.assertRaises(ValueError):self.feed.completed(count=64)
    def test_product_change_and_slow_boundary_retry(self):
        self.b.product=lambda s:dict(id=888,symbol=s)
        self.assertFalse(self.feed.completed(count=64).bars)
        self.b.product=lambda s:dict(id=777,symbol=s)
        times=iter((216299,216301,216301))
        self.feed.clock=lambda:next(times)
        self.assertFalse(self.feed.completed(count=64).bars)
    def test_live_preview_reuses_native_decisions_no_commands(self):
        path=self.archive()
        rt=op.Runtime(self.root,self.j,self.collector,self.registry,self.config,path,
            clock=lambda:self.b.now,adapter=Adapter(self.c),live_market=self.feed)
        out=rt.cycle(leverage=self.feed.leverage())
        self.assertEqual(out["preview"]["status"],"allocated",out)
        self.assertTrue(out["preview"]["market_origin_verified"])
        self.assertFalse(self.j.report()["commands"])
        self.assertTrue(all(c[0]=="GET" for c in self.calls))
    def test_late_current_quote_is_valid_with_completed_bar(self):
        self.b.now=216150
        out=op.preview_bars(self.feed.completed(count=64).bars,self.config,self.collector_flat(),
            self.registry,self.j,now=self.b.now,adapter=Adapter(self.c))
        self.assertEqual(out["status"],"allocated",out)
