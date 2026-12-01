"""Public market stream integration; independent of order execution."""
import asyncio
import json
import logging
import time
from btc_v2_research.okx_public import URL, INSTRUMENT, CHANNELS
from btc_v2_research.okx_context import Context
from btc_v2_research.okx_depth import Depth
from btc_v2_research.okx_liquidations import Liquidations

async def run(registry, stop, multiplier, connect):
    delay=1
    channels=set(CHANNELS)|{"books","liquidation-orders"}
    args=[{"channel":c,"instId":INSTRUMENT} for c in sorted(channels-{"liquidation-orders"})]
    args.append({"channel":"liquidation-orders","instType":"SWAP"})
    while not stop.is_set():
        generation=registry.reset_market()
        context=Context(multiplier)
        depth=Depth()
        liquidations=Liquidations()
        depth_stamp=None
        last_depth_report=0
        channel=None
        try:
            async with connect(URL,open_timeout=10,max_size=2_000_000,max_queue=64) as ws:
                await ws.send(json.dumps({"op":"subscribe","args":args}))
                pending=set(channels)
                deadline=time.monotonic()+15
                while not stop.is_set():
                    if pending and time.monotonic()>deadline:
                        raise TimeoutError("subscription_timeout")
                    try:
                        raw=await asyncio.wait_for(ws.recv(),5)
                    except asyncio.TimeoutError:
                        await ws.send("ping")
                        raw=await asyncio.wait_for(ws.recv(),10)
                    if raw=="pong":
                        continue
                    msg=json.loads(raw)
                    arg=msg.get("arg",{})
                    channel=arg.get("channel")
                    if msg.get("event")=="error":
                        raise ValueError("subscription_error:"+str(msg.get("code","unknown")))
                    if msg.get("event")=="subscribe":
                        if channel in channels and (arg.get("instId")==INSTRUMENT or
                            channel=="liquidation-orders" and arg.get("instType")=="SWAP"):
                            pending.discard(channel)
                        continue
                    if "data" not in msg:
                        continue
                    now=time.time()
                    if channel=="liquidation-orders":
                        liquidations.ingest(msg,multiplier,now)
                    elif arg.get("instId")!=INSTRUMENT:
                        raise ValueError("foreign_instrument")
                    elif channel=="books":
                        for row in msg["data"]:
                            stamp=int(row["ts"])/1000
                            if not 0<=now-stamp<=10:
                                raise ValueError("stale_depth")
                            depth.apply(msg["action"],row)
                            depth_stamp=stamp
                    elif channel in CHANNELS:
                        context.ingest(msg,now)
                    else:
                        raise ValueError("unexpected_channel")
                    if pending:
                        continue
                    values=context.observations(now)
                    imbalance=depth.imbalance()
                    if depth.seq is not None and now-last_depth_report>=30:
                        mid=(max(depth.bids)+min(depth.asks))/2
                        logging.getLogger(__name__).warning(
                            'OKX depth coverage: bids=%d asks=%d bid_bps=%.3f ask_bps=%.3f imbalance_available=%s shadow_5bps=%s',
                            len(depth.bids),len(depth.asks),float((mid-min(depth.bids))/mid*10000),
                            float((max(depth.asks)-mid)/mid*10000),imbalance is not None,depth.imbalance(bps=5))
                        last_depth_report=now
                    values["book"]=None if imbalance is None or depth_stamp is None or not 0<=now-depth_stamp<=10 else dict(
                        event_time=depth_stamp,available_at=now,provider="okx_public",
                        local_window_observed=True,exchange_completeness_verified=False,imbalance=imbalance)
                    values["liquidations"]=liquidations.observation(now,context.started)
                    for name in ("flow","book","oi","funding","liquidations"):
                        registry.publish(name,values[name],now,generation)
                    delay=1
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "OKX session reset: channel=%s error=%s detail=%s",
                channel, type(exc).__name__, str(exc)[:200])
        finally:
            registry.reset_market()
        for _ in range(delay):
            if stop.is_set():
                return
            await asyncio.sleep(1)
        delay=min(60,delay*2)
