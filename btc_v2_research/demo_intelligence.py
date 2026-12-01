"""Live, keyless BTCUSDT context with explicit local-session quality.

Bybit data is cross-venue context, not Delta fill evidence. Locally observed
windows are never described as proof of exchange-wide message completeness.
"""
import asyncio
from collections import deque
import json
import math
import threading
import time

from btc_v2_research.trade_flow import TradeFlow
from btc_v2_research.book_state import BookState
from btc_v2_research.liquidations import normalize
from btc_v2_research.liquidation_stream import RollingLiquidations
from btc_v2_research.weighted_features import evaluate
from btc_v2_research.intraday_signals import signal

TOPICS=("publicTrade.BTCUSDT","orderbook.1000.BTCUSDT","tickers.BTCUSDT","allLiquidation.BTCUSDT")


class LiveObservation:
    def __init__(self, row):
        self.row=row
    def at(self,asof,max_age):
        row=self.row
        if not row or row.get("local_window_observed") is not True:
            return None
        event,available=row["event_time"],row["available_at"]
        if not all(math.isfinite(x) for x in (event,available,asof)) or not event<=available<=asof or asof-event>max_age:
            return None
        return row


class Intelligence:
    def __init__(self):
        self.lock=threading.RLock()
        self.disconnect()
    def disconnect(self):
        with self.lock:
            self.started=None;self.last=None;self.flow=TradeFlow();self.book=BookState(depth=1000)
            self.liquidations=RollingLiquidations();self.ticker={};self.oi=deque(maxlen=400)
            self.book_row=None;self.ticker_stamp=None;self.book_stamp=None
            self.error_type=None
    def connect(self,now):
        self.disconnect()
        with self.lock:self.started=now;self.last=now
    def ingest(self,message,now):
        with self.lock:
            if self.started is None or not math.isfinite(now) or now<self.last:
                raise ValueError("inactive_or_backward_session")
            topic=message.get("topic")
            if topic not in TOPICS:
                raise ValueError("unexpected_topic")
            source=message.get("ts")
            if isinstance(source,bool) or not isinstance(source,(int,float)) or not 0<=now-source/1000<=10:
                raise ValueError("stale_or_future_stream_data")
            self.last=now
            if topic==TOPICS[0]:
                self.flow.ingest(message,now)
            elif topic==TOPICS[1]:
                self.book_row=self.book.apply(message);self.book_stamp=source/1000
            elif topic==TOPICS[2]:
                row=message["data"]
                if row.get("symbol")!="BTCUSDT":raise ValueError("foreign_ticker")
                if message.get("type")=="snapshot":self.ticker={}
                elif message.get("type")!="delta" or not self.ticker:raise ValueError("ticker_snapshot_required")
                self.ticker.update(row);self.ticker_stamp=source/1000
                oi=float(self.ticker["openInterest"])
                if not math.isfinite(oi) or oi<=0:raise ValueError("invalid_oi")
                if not self.oi or now-self.oi[-1][0]>=1:self.oi.append((now,oi))
            else:
                for row in normalize(message):self.liquidations.add(row,now)

    def observations(self,asof):
        with self.lock:
            active=self.started is not None and self.last is not None and 0<=asof-self.last<=20
            age=asof-self.started if self.started is not None else 0
            def row(stamp,**fields):
                return dict(event_time=stamp,available_at=stamp,local_window_observed=True,
                            provider="bybit_public",exchange_completeness_verified=False,**fields)
            out=dict(flow=None,book=None,oi=None,funding=None,liquidations=None)
            if not active:return out
            retained_flow=not self.flow.evicted or (self.flow.rows and self.flow.rows[0][1]<=asof-60)
            if age>=60 and retained_flow:
                r=self.flow.summary(asof)["windows"]["60"]
                total=r["buy_btc"]+r["sell_btc"]
                recent=[x for x in self.flow.rows if 0<=asof-x[1]<=30]
                if total>0 and recent:out["flow"]=row(max(x[1] for x in recent),delta_ratio=r["volume_delta_btc"]/total)
            if self.book_row and 0<=asof-self.book_stamp<=10:
                depth=self.book_row["depth"]["10"]
                if depth["band_covered"] and depth["imbalance"] is not None:
                    out["book"]=row(self.book_stamp,imbalance=depth["imbalance"])
            if self.ticker_stamp is not None and 0<=asof-self.ticker_stamp<=20:
                # Compare like units over a real observed five-minute interval.
                previous=[x for x in self.oi if 300<=asof-x[0]<=315]
                if previous and self.oi:
                    out["oi"]=row(self.ticker_stamp,change_pct=(self.oi[-1][1]/previous[-1][1]-1)*100)
                if str(self.ticker.get("fundingIntervalHour"))=="8":
                    rate=float(self.ticker["fundingRate"])
                    if math.isfinite(rate):out["funding"]=row(self.ticker_stamp,funding_rate=rate)
            retained_liquidations=not self.liquidations.evicted or (self.liquidations.events and
                self.liquidations.events[0]["event_timestamp_ms"]/1000<=asof-60)
            if age>=60 and retained_liquidations:
                events=[e for e in self.liquidations.events if 0<=asof-e["event_timestamp_ms"]/1000<=60]
                if events:
                    # Official Bybit S is liquidated POSITION side: a liquidated
                    # short (Sell) produces forced buying, and vice versa.
                    out["liquidations"]=row(max(e["event_timestamp_ms"]/1000 for e in events),
                        forced_buy_notional=sum(e["estimated_notional_usdt"] for e in events if e["reported_side"]=="Sell"),
                        forced_sell_notional=sum(e["estimated_notional_usdt"] for e in events if e["reported_side"]=="Buy"))
            return out

    def diagnostics(self,asof):
        """Explain missing context without treating a quiet feed as a zero signal."""
        if isinstance(asof,bool) or not isinstance(asof,(int,float)) or not math.isfinite(asof):
            raise ValueError('invalid_diagnostic_time')
        with self.lock:
            values=self.observations(asof)
            age=None if self.started is None else asof-self.started
            active=self.last is not None and 0<=asof-self.last<=20 and age is not None and age>=0
            features={}
            for name,value in values.items():
                if value is not None:
                    features[name]=dict(status='available',reason='observed_local_window')
                    continue
                if self.started is None:reason='stream_disconnected'
                elif not active:reason='stream_stale_or_clock_invalid'
                elif name=='flow':
                    reason='window_warmup' if age<60 else 'no_recent_trades_or_incomplete_window'
                elif name=='book':
                    reason='book_snapshot_required' if self.book_row is None else (
                        'book_stale' if self.book_stamp is None or not 0<=asof-self.book_stamp<=10 else 'requested_depth_band_uncovered')
                elif name in ('oi','funding'):
                    if self.ticker_stamp is None:reason='ticker_snapshot_required'
                    elif not 0<=asof-self.ticker_stamp<=20:reason='ticker_stale'
                    elif name=='oi':reason='five_minute_window_warmup_or_gap'
                    else:reason='funding_interval_unverified'
                else:
                    # The socket can be live while no liquidation events arrive.
                    # No event is not evidence of exchange-wide zero liquidations.
                    reason='window_warmup' if age<60 else 'no_recent_events_or_incomplete_window'
                features[name]=dict(status='unavailable',reason=reason)
            features['macro']=dict(status='unavailable',reason='provider_not_configured')
            return dict(provider='bybit_public',symbol='BTCUSDT',stream_active=active,
                        stream_session_age=age,exchange_completeness_verified=False,
                        feature_diagnostics=features)

    def evaluate(self,candles,*,clock=time.time):
        # Collecting candles takes time while streams continue arriving. Evaluate
        # at the actual decision time, not a rounded pre-collection timestamp.
        asof=clock()
        if not 0<=asof-candles["asof"]<=90:raise ValueError("stale_candle_collection")
        context=signal(candles["five"],candles["fifteen"],candles["hour"],asof)
        values=self.observations(asof)
        liq=values.pop("liquidations")
        # Context scoring's explicit coverage flag refers to the locally
        # observed window only; the separate completeness flag remains false.
        if liq is not None:liq=dict(liq,coverage_verified=True)
        weighted=evaluate(context,asof,
            *(LiveObservation(values[k]) for k in ("flow","oi","funding","book")),liquidations=liq)
        weighted["availability"]="live_local_session_observations"
        weighted["exchange_completeness_verified"]=False
        return dict(context=context,weighted=weighted,execution_eligible=False,
                    intelligence_diagnostics=self.diagnostics(asof))


async def stream(state,stop,*,connect=None):
    if connect is None:
        from websockets.asyncio.client import connect
    delay=1
    while not stop.is_set():
        try:
            async with connect("wss://stream.bybit.com/v5/public/linear",open_timeout=10,
                               ping_interval=15,ping_timeout=10,max_size=2_000_000,max_queue=64) as ws:
                subscribed_at=time.time()
                await ws.send(json.dumps({"op":"subscribe","args":list(TOPICS)}))
                buffered=[]
                while True:
                    remaining=10-(time.time()-subscribed_at)
                    if remaining<=0:raise ValueError("subscription_timeout")
                    ack=json.loads(await asyncio.wait_for(ws.recv(),remaining))
                    received=time.time()
                    if ack.get("op")=="subscribe":
                        if ack.get("success") is not True:raise ValueError("subscription_not_confirmed")
                        break
                    if ack.get("topic") not in TOPICS or len(buffered)>=64:
                        raise ValueError("unexpected_or_excessive_pre_ack_data")
                    buffered.append((ack,received))
                state.connect(subscribed_at);delay=1
                for message,received in buffered:state.ingest(message,received)
                while not stop.is_set():
                    message=json.loads(await asyncio.wait_for(ws.recv(),20))
                    if message.get("op") in ("pong","ping"):continue
                    state.ingest(message,time.time())
        except asyncio.CancelledError:
            state.disconnect();raise
        except Exception as exc:
            state.disconnect();state.error_type=type(exc).__name__
        for _ in range(delay):
            if stop.is_set():break
            await asyncio.sleep(1)
        delay=min(60,delay*2)
