"""Optional public WebSocket research process; requires websockets."""
import asyncio
import json
import time
from collections import deque
from btc_v2_research.liquidation_clusters import analyze
from btc_v2_research.liquidations import normalize, TOPIC, WS_URL

class RollingLiquidations:
    def __init__(self, capacity=20000):
        self.events=deque(maxlen=capacity)
        self.evicted=0
        self.duplicate_candidates=0
        self.connected_since=None
        self.last_message=None
        self.rejected=0
    def add(self,event,now=None):
        now=time.time() if now is None else now
        if abs(now-event["event_timestamp_ms"]/1000)>300:
            self.rejected+=1
            return False
        if any(e==event for e in list(self.events)[-128:]):
            self.duplicate_candidates+=1
        if len(self.events)==self.events.maxlen:
            self.evicted+=1
        self.events.append(event)
        return True
    def summary(self,now=None):
        now=time.time() if now is None else now
        result={}
        for seconds in (60,300):
            rows=[e for e in self.events if 0<=now-e["event_timestamp_ms"]/1000<=seconds]
            result[str(seconds)]={"count":len(rows),"reported_side_notional_usdt":{
                side:sum(e["estimated_notional_usdt"] for e in rows if e["reported_side"]==side)
                for side in ("Buy","Sell")}}
        return {"duplicate_candidates":self.duplicate_candidates,"rejected_events":self.rejected,
                "session_age_seconds":None if self.connected_since is None else max(0,now-self.connected_since),
                "last_message_age_seconds":None if self.last_message is None else max(0,now-self.last_message),
                "windows":result,"capacity_evictions":self.evicted,"coverage":"observed_events_only","cluster_metrics":analyze(self.events,now)}

async def run(emit):
    from websockets.asyncio.client import connect
    delay=1
    rolling=RollingLiquidations()
    while True:
        try:
            async with connect(WS_URL,open_timeout=10,ping_interval=15,ping_timeout=10,max_size=262144,max_queue=16) as ws:
                await ws.send(json.dumps({"op":"subscribe","args":[TOPIC]}))
                ack=json.loads(await asyncio.wait_for(ws.recv(),10))
                if ack.get("op")!="subscribe" or ack.get("success") is not True:
                    raise ValueError("subscription not confirmed")
                delay=1
                rolling=RollingLiquidations()
                rolling.connected_since=time.time()
                emit({"status":"subscribed","coverage":"not_verified"})
                while True:
                    try:
                        raw=await asyncio.wait_for(ws.recv(),20)
                    except asyncio.TimeoutError:
                        await ws.send(json.dumps({"op":"ping"}))
                        raw=await asyncio.wait_for(ws.recv(),10)
                    rolling.last_message=time.time()
                    message=json.loads(raw)
                    for event in normalize(message):
                        rolling.add(event)
                    emit({"status":"message_received",**rolling.summary()})
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            emit({"status":"disconnected","error":type(exc).__name__,"retry_seconds":delay})
            await asyncio.sleep(delay)
            delay=min(60,delay*2)

if __name__=="__main__":
    import argparse
    import sqlite3
    from btc_v2_research.liquidation_store import LiquidationStore
    parser=argparse.ArgumentParser()
    parser.add_argument("--directory",required=True)
    args=parser.parse_args()
    store=LiquidationStore(args.directory)
    last_output=[None]
    def emit(report):
        try:
            store.append(report)
        except (OSError,sqlite3.Error,ValueError) as exc:
            report={**report,"storage_error":type(exc).__name__}
        now=time.monotonic()
        if last_output[0] is None or now-last_output[0]>=15:
            print(json.dumps(report,allow_nan=False),flush=True)
            last_output[0]=now
    try:
        asyncio.run(run(emit))
    finally:
        store.close()
