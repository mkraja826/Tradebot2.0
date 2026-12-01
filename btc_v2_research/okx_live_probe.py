"""Public market data only; never imports a broker or execution engine."""
import asyncio
import json
import threading
import time
from btc_v2_research.okx_runtime import discover
from btc_v2_research.okx_unified_stream import run
from btc_v2_research.unified_intelligence import Registry

async def probe():
    from websockets.asyncio.client import connect
    registry=Registry()
    stop=threading.Event()
    multiplier=await asyncio.to_thread(discover)
    task=asyncio.create_task(run(registry,stop,multiplier,connect))
    seen=set()
    try:
        for _ in range(70):
            await asyncio.sleep(5)
            snapshot=registry.snapshot(time.time())
            seen.update(k for k,v in snapshot["observations"].items() if v is not None)
            if {"flow","book","oi","funding"} <= seen:
                break
    finally:
        stop.set()
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)
    required={"flow","book","oi","funding"}
    print(json.dumps({"observed":sorted(seen),"missing":sorted(required-seen),
                      "liquidation_observed":"liquidations" in seen}))
    return 0 if required <= seen else 1

if __name__=="__main__":
    raise SystemExit(asyncio.run(probe()))
