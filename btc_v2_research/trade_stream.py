import asyncio
import json
import time
from btc_v2_research.trade_flow import TradeFlow, TOPIC

async def run(emit):
    from websockets.asyncio.client import connect
    delay=1
    while True:
        flow=TradeFlow()
        started=time.time()
        try:
            async with connect("wss://stream.bybit.com/v5/public/linear",open_timeout=10,ping_interval=15,ping_timeout=10,max_size=262144,max_queue=16) as ws:
                await ws.send(json.dumps({"op":"subscribe","args":[TOPIC]}))
                ack=json.loads(await asyncio.wait_for(ws.recv(),10))
                if ack.get("op")!="subscribe" or ack.get("success") is not True:
                    raise ValueError("subscription failed")
                last=0
                while True:
                    message=json.loads(await asyncio.wait_for(ws.recv(),20))
                    if message.get("topic")!=TOPIC:
                        continue
                    now=time.time()
                    flow.ingest(message,now)
                    delay=1
                    tick=time.monotonic()
                    if tick-last>=15:
                        emit({"status":"observed","session_started":started,"session_age_seconds":now-started,**flow.summary(now)})
                        last=tick
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            emit({"status":"reconnecting","error":type(exc).__name__,"retry_seconds":delay})
            await asyncio.sleep(delay)
            delay=min(60,delay*2)

if __name__=="__main__":
    asyncio.run(run(lambda report:print(json.dumps(report,allow_nan=False),flush=True)))
